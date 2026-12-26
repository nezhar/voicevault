# VoiceVault UI

Modern React frontend for VoiceVault enterprise voice intelligence platform.

## Features

- **Entry Management**: Create entries from URLs or file uploads
- **Real-time Status**: Live job status updates with polling
- **Chat Interface**: Interactive chat with processed transcripts (placeholder for future AI integration)
- **Responsive Design**: Clean, mobile-friendly interface using Tailwind CSS
- **Type Safety**: Full TypeScript support

## Tech Stack

- **React 18** with TypeScript
- **Vite** for fast development and building
- **Tailwind CSS** for styling
- **Lucide React** for icons
- **Axios** for API communication

## Development

```bash
# Install dependencies
npm install

# Start development server
npm run dev

# Build for production
npm run build
```

## API Integration

The UI communicates with the VoiceVault API at `/api` endpoints:

- `POST /api/entries/upload` - Upload audio/video files
- `POST /api/entries/url` - Create entry from URL
- `GET /api/entries` - List all entries with pagination
- `GET /api/entries/{id}` - Get specific entry

## Components

- **EntryForm**: Handles file uploads and URL submissions
- **AppHeader**: Search (`/` or Ctrl/⌘K), "New entry" and the account menu (tokens, admin, settings, log out)
- **EntryList**: The list's heading, Active/Archived switch, cards, loading skeletons and empty states
- **EntryCard**: One entry: length, language, speakers, the summary's opening and processing steps;
  the title links to the entry page, the other actions are in its "⋯" menu
- **EntryPage**: One entry at `/entries/<id>`: transcript and player (`TranscriptView`) beside the
  chat (`ChatPanel`), summary, details and edit history tabs

## Status Flow

1. **NEW** - Entry created, queued for processing
2. **IN_PROGRESS** - Being processed by workers
3. **READY** - Transcript available, chat enabled
4. **ERROR** - Processing failed with error message

## Future Enhancements

- Real AI chat integration with transcript content
- Advanced filtering and search
- Batch operations
- Export functionality
- User management
