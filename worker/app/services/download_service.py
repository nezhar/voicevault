import os
import asyncio
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import getproxies
from contextlib import asynccontextmanager, nullcontext
import httpx
import yt_dlp
from loguru import logger

from app.core.config import settings
from app.services.s3_service import S3Service
from app.services.audio_conversion_service import AudioConversionService
from app.services.public_network import (
    AddressRefused,
    Resolver,
    checked_targets,
    public_addresses_only,
    resolve_host,
)

MAX_REDIRECTS = 10

DIRECT_FILE_EXTENSIONS = {
    ".mp3",
    ".mp4",
    ".wav",
    ".ogg",
    ".flac",
    ".m4a",
    ".webm",
    ".aac",
    ".opus",
    ".mkv",
    ".avi",
    ".mov",
    ".wma",
    ".ts",
}


class DownloadService:
    def __init__(self):
        self.download_dir = Path(settings.download_dir)
        self.download_dir.mkdir(exist_ok=True)
        self.s3_service = S3Service()
        self.conversion_service = AudioConversionService()
        # Replaced in tests
        self.transport: httpx.AsyncBaseTransport | None = None
        self.resolver: Resolver = resolve_host

    def _is_supported_url(self, url: str) -> bool:
        """Check if URL is from supported domains"""

        try:
            # hostname, unlike netloc, leaves out user:password@ and the port
            host = (urlparse(url).hostname or "").rstrip(".")
            return any(
                host == domain or host.endswith(f".{domain}")
                for domain in map(str.lower, settings.supported_url_domains)
            )

        except Exception as e:
            logger.error(f"Error parsing URL {url}: {str(e)}")
            return False

    def _is_direct_file_url(self, url: str) -> bool:
        """Check if URL points directly to an audio/video file by extension"""
        try:
            parsed = urlparse(url)
            suffix = Path(parsed.path).suffix.lower()
            return suffix in DIRECT_FILE_EXTENSIONS
        except Exception:
            return False

    @asynccontextmanager
    async def _open(self, client: httpx.AsyncClient, method: str, url: str):
        """Request a URL and yield the open response, following redirects.

        Redirects are followed here and not by httpx, so the address of every
        hop is checked before it is contacted.
        """

        for _ in range(MAX_REDIRECTS + 1):
            targets = await checked_targets(
                url,
                self.resolver,
                allow_private=settings.download_allow_private_networks,
            )
            response = await self._send(client, method, targets)
            try:
                if not response.has_redirect_location:
                    yield response
                    return
                url = str(httpx.URL(url).join(response.headers["location"]))
            finally:
                await response.aclose()
        raise AddressRefused("the URL redirects too often")

    @staticmethod
    async def _send(client, method, targets) -> httpx.Response:
        for position, (target, headers, extensions) in enumerate(targets, start=1):
            request = client.build_request(
                method,
                target,
                headers=headers,
                extensions=extensions,
            )
            try:
                return await client.send(request, stream=True)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                # The next checked address, e.g. IPv4 after an unreachable IPv6 one
                if position == len(targets):
                    raise

    async def _download_direct_file(
        self,
        url: str,
        entry_id: str,
    ) -> tuple[bool, tuple[str, str] | None, str | None]:
        """Download a direct file URL using httpx"""
        try:
            async with httpx.AsyncClient(
                transport=self.transport,
                follow_redirects=False,
                timeout=httpx.Timeout(300, connect=15),
                # Connections are pooled by address, and a pinned address may
                # serve several hosts: never reuse one that was opened for another.
                limits=httpx.Limits(max_keepalive_connections=0),
                # A proxy (HTTP_PROXY/HTTPS_PROXY) would connect to an address
                # this worker never checked.
                trust_env=settings.download_allow_private_networks,
            ) as client:
                # Try HEAD first to check size before downloading
                try:
                    async with self._open(client, "HEAD", url) as head:
                        content_length = head.headers.get("content-length")
                except (httpx.HTTPError, OSError):
                    content_length = None  # HEAD not supported - proceed with GET
                if (
                    content_length
                    and content_length.isdigit()
                    and int(content_length) > settings.max_upload_size
                ):
                    return (
                        False,
                        None,
                        f"File too large: {content_length} bytes (max: {settings.max_upload_size} bytes)",
                    )

                # Determine filename from URL path
                parsed = urlparse(url)
                filename = Path(parsed.path).name or f"audio_{entry_id}"
                ext = Path(filename).suffix.lower() or ".mp3"
                local_path = self.download_dir / f"{entry_id}{ext}"

                total_size = 0
                async with self._open(client, "GET", url) as response:
                    response.raise_for_status()
                    with open(local_path, "wb") as f:
                        async for chunk in response.aiter_bytes(chunk_size=65536):
                            total_size += len(chunk)
                            if total_size > settings.max_upload_size:
                                local_path.unlink(missing_ok=True)
                                return (
                                    False,
                                    None,
                                    f"File too large (max: {settings.max_upload_size} bytes)",
                                )
                            f.write(chunk)

                logger.info(
                    f"Entry {entry_id}: Direct download complete ({total_size} bytes) -> {local_path}",
                )
                return True, (str(local_path), filename), None

        except AddressRefused as e:
            # "Invalid URL" makes it a permanent error, see is_permanent_error
            return False, None, f"Invalid URL: {e}"
        except httpx.HTTPStatusError as e:
            return False, None, f"HTTP error downloading file: {e.response.status_code}"
        except Exception as e:
            return False, None, f"Direct download error: {str(e)}"

    def _get_ydl_opts(self, entry_id: str) -> dict:
        """Get yt-dlp options for download"""

        opts = {
            "format": "bestaudio/best[height<=720][ext=mp4]/best[height<=720]/best[ext=mp4]/best",
            "outtmpl": str(self.download_dir / f"{entry_id}.%(ext)s"),
            "max_filesize": settings.max_upload_size,
            "quiet": True,
            "no_warnings": True,
            "extractaudio": False,  # Keep original format, will convert to MP3 later
            "writeinfojson": False,
            "writesubtitles": False,
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "referer": "https://www.youtube.com/",
            "http_headers": {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-us,en;q=0.5",
                "Accept-Encoding": "gzip,deflate",
                "Accept-Charset": "ISO-8859-1,utf-8;q=0.7,*;q=0.7",
                "Connection": "keep-alive",
            },
            "socket_timeout": 30,
            "retries": 3,
            # Anti-bot measures
            "sleep_interval": 1,
            "max_sleep_interval": 5,
            "sleep_interval_requests": 1,
        }

        # Add cookie support if available
        cookie_file = Path("/app/cookies.txt")
        if cookie_file.exists():
            opts["cookiefile"] = str(cookie_file)
            logger.info(f"Using cookie file for entry {entry_id}")

        return opts

    async def download_from_url(
        self,
        url: str,
        entry_id: str,
    ) -> tuple[bool, tuple[str, str, int | None] | None, str | None]:
        """
        Download video/audio from URL and upload to S3.
        Supports direct file URLs (e.g. .mp3/.mp4) as well as yt-dlp-supported platforms.

        Returns:
            Tuple[success, (s3_key, filename, file_size_bytes), error_message]
            file_size_bytes is None when the stored object's size could not be read.
        """
        # Clean up any leftover .part files from previous failed downloads
        self.cleanup_part_files(entry_id)

        try:
            if self._is_direct_file_url(url):
                # Direct file URL – download via HTTP without yt-dlp
                logger.info(
                    f"Entry {entry_id}: Direct file URL detected, downloading via HTTP",
                )
                success, local_file_info, error_msg = await self._download_direct_file(
                    url,
                    entry_id,
                )
            elif self._is_supported_url(url):
                # Platform URL (YouTube, Vimeo, …) – use yt-dlp
                ydl_opts = self._get_ydl_opts(entry_id)
                loop = asyncio.get_event_loop()
                success, local_file_info, error_msg = await loop.run_in_executor(
                    None,
                    self._download_sync,
                    url,
                    ydl_opts,
                    entry_id,
                )
            else:
                error_msg = f"Unsupported URL. Supported platforms: {', '.join(settings.supported_url_domains)}. Direct audio/video file URLs (e.g. .mp3, .mp4) are also accepted."
                logger.warning(f"Entry {entry_id}: {error_msg}")
                return False, None, error_msg

            if success and local_file_info:
                local_file_path, filename = local_file_info

                # Get original file size for traffic reduction logging
                original_size = os.path.getsize(local_file_path)

                # Convert to MP3 before uploading to S3 (reduces S3 traffic)
                logger.info(
                    f"Entry {entry_id}: Converting downloaded file ({original_size} bytes) to MP3 before S3 upload",
                )
                (
                    conversion_success,
                    mp3_s3_key,
                    conversion_error,
                ) = await self.conversion_service.convert_local_to_mp3_and_upload(
                    local_file_path,
                    entry_id,
                )

                # Clean up original downloaded file
                try:
                    os.unlink(local_file_path)
                except Exception as e:
                    logger.warning(
                        f"Failed to cleanup original file {local_file_path}: {str(e)}",
                    )

                if conversion_success:
                    # Get MP3 file size from S3 to calculate traffic reduction
                    mp3_file_info = self.s3_service.get_file_info(mp3_s3_key)
                    mp3_size = mp3_file_info.get("size", 0) if mp3_file_info else 0

                    # Log traffic reduction benefits
                    if mp3_size > 0 and mp3_size < original_size:
                        saved_bytes = original_size - mp3_size
                        logger.info(
                            f"Entry {entry_id}: Conversion reduced S3 upload size by {saved_bytes} bytes ({saved_bytes / (1024 * 1024):.1f} MB)",
                        )
                        logger.info(
                            f"Entry {entry_id}: S3 traffic reduction: {(saved_bytes / original_size) * 100:.1f}%",
                        )

                    logger.info(
                        f"Entry {entry_id}: Successfully downloaded, converted, and uploaded to S3: {mp3_s3_key}",
                    )
                    mp3_filename = Path(mp3_s3_key).name
                    # None, not 0, when the HEAD failed: an unknown size must
                    # stay NULL so the admin dashboard reports it as missing
                    # rather than silently counting the file as zero bytes.
                    return (
                        True,
                        (mp3_s3_key, mp3_filename, mp3_size or None),
                        None,
                    )
                else:
                    return (
                        False,
                        None,
                        f"Failed to convert and upload file: {conversion_error}",
                    )
            else:
                logger.error(f"Entry {entry_id}: Download failed - {error_msg}")
                return False, None, error_msg

        except Exception as e:
            error_msg = f"Unexpected download error: {str(e)}"
            logger.error(f"Entry {entry_id}: {error_msg}")
            return False, None, error_msg

    @staticmethod
    def _address_guard():
        """A supported site may still redirect or link to another host.

        Behind a proxy the proxy makes the connections, and it is usually on a
        private address itself.
        """

        if settings.download_allow_private_networks or getproxies():
            return nullcontext()
        return public_addresses_only()

    def _download_sync(
        self,
        url: str,
        ydl_opts: dict,
        entry_id: str,
    ) -> tuple[bool, str | None, str | None]:
        """Synchronous download function to run in executor"""

        try:
            with self._address_guard(), yt_dlp.YoutubeDL(ydl_opts) as ydl:
                # Extract info first to get filename
                info = ydl.extract_info(url, download=False)

                # Check file size if available - use max_upload_size for downloads (chunking will handle Groq limits)
                if "filesize" in info and info["filesize"]:
                    if info["filesize"] > settings.max_upload_size:
                        return (
                            False,
                            None,
                            f"File too large: {info['filesize']} bytes (max: {settings.max_upload_size} bytes)",
                        )

                # Download the file
                ydl.download([url])

                # Find the downloaded file - use the entry_id passed as parameter
                # Filter out temporary .part files created during download
                downloaded_files = [
                    f
                    for f in self.download_dir.glob(f"{entry_id}.*")
                    if f.suffix != ".part"
                ]

                if downloaded_files:
                    downloaded_file = downloaded_files[0]
                    file_path = str(downloaded_file)

                    # Extract original filename from video info
                    original_filename = info.get("title", f"video_{entry_id}")
                    # Sanitize filename for filesystem
                    safe_filename = "".join(
                        c
                        for c in original_filename
                        if c.isalnum() or c in (" ", "-", "_")
                    ).strip()
                    safe_filename = safe_filename[:100]  # Limit length

                    # Get file extension from downloaded file
                    file_extension = downloaded_file.suffix
                    full_filename = f"{safe_filename}{file_extension}"

                    # Create symbolic link with original filename
                    link_path = self.download_dir / full_filename

                    # Remove existing link if it exists
                    if link_path.exists() or link_path.is_symlink():
                        link_path.unlink()

                    try:
                        # Create symbolic link
                        link_path.symlink_to(downloaded_file.name)
                        logger.info(
                            f"Created link: {link_path} -> {downloaded_file.name}",
                        )
                    except Exception as e:
                        logger.warning(f"Failed to create symbolic link: {str(e)}")

                    return True, (file_path, full_filename), None
                else:
                    return False, None, "Downloaded file not found"

        except yt_dlp.DownloadError as e:
            error_msg = f"yt-dlp error: {str(e)}"

            # Check if it's a YouTube authentication error
            if "Sign in to confirm you're not a bot" in str(e):
                logger.warning(
                    f"YouTube requires authentication for entry {entry_id}. Consider adding cookies.txt file.",
                )
                error_msg += " (Tip: Add cookies.txt file to /app/cookies.txt for authenticated downloads)"

            return False, None, error_msg
        except Exception as e:
            return False, None, f"Download error: {str(e)}"

    def cleanup_failed_download(self, entry_id: str):
        """Clean up any partial downloads for failed entries"""

        try:
            pattern = f"{entry_id}.*"
            for file_path in self.download_dir.glob(pattern):
                file_path.unlink()
                logger.info(f"Cleaned up partial download: {file_path}")
        except Exception as e:
            logger.error(f"Error cleaning up files for entry {entry_id}: {str(e)}")

    def cleanup_part_files(self, entry_id: str):
        """Clean up .part files that may be left over from incomplete downloads"""

        try:
            pattern = f"{entry_id}.*.part"
            for file_path in self.download_dir.glob(pattern):
                file_path.unlink()
                logger.info(f"Cleaned up .part file: {file_path}")
        except Exception as e:
            logger.warning(
                f"Failed to cleanup .part files for entry {entry_id}: {str(e)}",
            )

    def is_permanent_error(self, error_message: str) -> bool:
        """Determine if an error is permanent and should not be retried"""

        permanent_error_patterns = [
            "Unsupported URL",
            "Private video",
            "Video unavailable",
            "This video is not available",
            "Invalid URL",
            "is not a public address",
            "File too large",
            "Unsupported file format",
            "Sign in to confirm you're not a bot",  # YouTube auth error
        ]

        return any(
            pattern.lower() in error_message.lower()
            for pattern in permanent_error_patterns
        )

    def is_youtube_auth_error(self, error_message: str) -> bool:
        """Check if error is related to YouTube authentication"""

        auth_error_patterns = [
            "Sign in to confirm you're not a bot",
            "Use --cookies-from-browser",
            "--cookies for the authentication",
            "This video is private",
            "Video unavailable",
        ]

        return any(
            pattern.lower() in error_message.lower() for pattern in auth_error_patterns
        )

    def get_file_info(self, file_path: str) -> dict:
        """Get basic file information"""

        try:
            path = Path(file_path)
            if not path.exists():
                return {}

            stat = path.stat()
            return {
                "size": stat.st_size,
                "extension": path.suffix,
                "name": path.name,
                "exists": True,
            }
        except Exception as e:
            logger.error(f"Error getting file info for {file_path}: {str(e)}")
            return {"exists": False}
