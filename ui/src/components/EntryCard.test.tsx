import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { EntryCard, OpenEntryOptions } from './EntryCard';
import { Entry, Project } from '../types';

const OWNER_ID = 'me';

const baseEntry: Entry = {
  id: 'entry-1',
  title: 'Quarterly Review',
  source_type: 'upload',
  status: 'READY',
  transcript: 'Transcript content',
  created_at: '2026-04-03T10:00:00Z',
  updated_at: '2026-04-03T10:00:00Z',
  archived: false,
  has_audio: false,
  owner: { id: OWNER_ID, display_name: 'Me' },
};

const baseProject: Project = {
  id: 'p1',
  name: 'Team Alpha',
  description: null,
  created_by: 'u1',
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  my_role: 'viewer',
  member_count: 2,
  entry_count: 5,
};

const makeEntry = (overrides: Partial<Entry> = {}): Entry => ({ ...baseEntry, ...overrides });

// Opens the card's menu; returns its item names, or none when the card has no menu.
const openMenu = () => {
  const button = screen.queryByRole('button', { name: /^Actions for / });
  if (!button) return [];
  fireEvent.click(button);
  return within(screen.getByRole('menu'))
    .getAllByRole('menuitem')
    .map((item) => item.textContent);
};
const choose = (name: string) => {
  if (!screen.queryByRole('menu')) openMenu();
  fireEvent.click(screen.getByRole('menuitem', { name }));
};

const renderCard = (props: {
  entry?: Entry;
  projects?: Project[];
  currentUserId?: string;
  onMoveEntry?: (entry: Entry) => void;
  onOpen?: (entry: Entry, options?: OpenEntryOptions) => void;
}) =>
  render(
    <EntryCard
      entry={props.entry ?? baseEntry}
      projects={props.projects ?? []}
      currentUserId={props.currentUserId ?? OWNER_ID}
      onOpen={props.onOpen ?? vi.fn()}
      onDelete={vi.fn()}
      onToggleArchive={vi.fn()}
      onEditMetadata={vi.fn()}
      onMoveEntry={props.onMoveEntry ?? vi.fn()}
    />,
  );

describe('EntryCard archive actions', () => {
  it('shows archive for ready active entries', () => {
    renderCard({});
    expect(openMenu()).toContain('Archive');
  });

  it('shows unarchive for archived entries', () => {
    renderCard({ entry: makeEntry({ archived: true }) });
    expect(openMenu()).toContain('Unarchive');
  });

  it('hides archive action for non-ready entries', () => {
    renderCard({ entry: makeEntry({ status: 'IN_PROGRESS' }) });
    const items = openMenu();
    expect(items).not.toContain('Archive');
    expect(items).not.toContain('Unarchive');
  });
});

describe('EntryCard project + permissions', () => {
  it('hides delete for non-owners and shows the project badge', () => {
    const entry = makeEntry({
      project_id: 'p1',
      owner: { id: 'other-user', display_name: 'Someone Else' },
    });
    const projects: Project[] = [
      { ...baseProject, id: 'p1', name: 'Team Alpha', my_role: 'viewer' },
    ];
    renderCard({ entry, projects, currentUserId: 'me' });

    expect(screen.getByText('Team Alpha')).toBeInTheDocument();
    expect(openMenu()).not.toContain('Delete');
  });
});

describe('move to project', () => {
  const editorProject: Project = {
    ...baseProject,
    id: 'p-editor',
    name: 'Editable',
    my_role: 'editor',
  };

  it('shows the move button for the entry owner only', () => {
    const { unmount } = renderCard({ projects: [editorProject] });
    expect(openMenu()).toContain('Move to project');
    unmount();

    renderCard({ projects: [editorProject], currentUserId: 'someone-else' });
    expect(openMenu()).not.toContain('Move to project');
  });

  it('clicking the move button calls onMoveEntry with the entry', () => {
    const onMoveEntry = vi.fn();
    renderCard({ onMoveEntry });

    choose('Move to project');
    expect(onMoveEntry).toHaveBeenCalledWith(expect.objectContaining({ id: 'entry-1' }));
  });
});

describe('transcript editing', () => {
  it('opens the editor for entries the user may edit', () => {
    const onOpen = vi.fn();
    renderCard({ onOpen });

    choose('Edit transcript');
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ id: 'entry-1' }), {
      panel: 'transcript',
      editTranscript: true,
    });
  });

  it('offers no editor to viewers or before the transcript is ready', () => {
    const shared = makeEntry({
      project_id: 'p1',
      owner: { id: 'other-user', display_name: 'Someone Else' },
    });
    const { unmount } = renderCard({ entry: shared, projects: [baseProject] });
    expect(openMenu()).not.toContain('Edit transcript');
    unmount();

    renderCard({ entry: makeEntry({ status: 'IN_PROGRESS', transcript: undefined }) });
    expect(openMenu()).not.toContain('Edit transcript');
  });

  it('marks an edited transcript', () => {
    const { unmount } = renderCard({});
    expect(screen.queryByText('Edited')).not.toBeInTheDocument();
    unmount();

    renderCard({ entry: makeEntry({ transcript_edited: true }) });
    expect(screen.getByText('Edited')).toBeInTheDocument();
  });
});

describe('EntryCard opening the entry page', () => {
  it('links the title to the page and opens it in place on a plain click', () => {
    const onOpen = vi.fn();
    renderCard({ onOpen, entry: makeEntry({ status: 'IN_PROGRESS', transcript: undefined }) });

    const link = screen.getByRole('link', { name: 'Quarterly Review' });
    expect(link).toHaveAttribute('href', '/entries/entry-1');
    fireEvent.click(link);
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ id: 'entry-1' }));
  });

  it('leaves a click with a modifier key to the browser, for a new tab', () => {
    const onOpen = vi.fn();
    renderCard({ onOpen });
    const link = screen.getByRole('link', { name: 'Quarterly Review' });
    // Seen after the card's handler; then stopped, as jsdom cannot open a new tab.
    const prevented: boolean[] = [];
    const record = (event: MouseEvent) => {
      prevented.push(event.defaultPrevented);
      event.preventDefault();
    };
    document.addEventListener('click', record);

    for (const modifier of [{ metaKey: true }, { ctrlKey: true }, { shiftKey: true }]) {
      fireEvent.click(link, modifier);
    }
    document.removeEventListener('click', record);
    expect(prevented).toEqual([false, false, false]);
    expect(onOpen).not.toHaveBeenCalled();
  });

  it('opens the page at the chat or the player from the menu', () => {
    const onOpen = vi.fn();
    renderCard({ onOpen, entry: makeEntry({ has_audio: true }) });

    choose('Chat with transcript');
    expect(onOpen).toHaveBeenLastCalledWith(expect.anything(), { panel: 'chat' });
    choose('Play audio');
    expect(onOpen).toHaveBeenLastCalledWith(expect.anything(), { panel: 'transcript' });
  });
});

describe('EntryCard menu', () => {
  it('lists every action an owner has, in groups, delete last', () => {
    renderCard({ entry: makeEntry({ has_audio: true }) });
    expect(openMenu()).toEqual([
      'Chat with transcript',
      'Play audio',
      'Edit transcript',
      'Edit details',
      'Move to project',
      'Archive',
      'Delete',
    ]);
    expect(screen.getAllByRole('separator')).toHaveLength(1);
  });

  it('has no menu when nothing is allowed', () => {
    const shared = makeEntry({
      status: 'IN_PROGRESS',
      transcript: undefined,
      project_id: 'p1',
      owner: { id: 'other-user', display_name: 'Someone Else' },
    });
    renderCard({ entry: shared, projects: [baseProject] });
    expect(screen.queryByRole('button', { name: /^Actions for / })).not.toBeInTheDocument();
  });

  it('archives and deletes from the menu', () => {
    const onToggleArchive = vi.fn().mockResolvedValue(undefined);
    const onDelete = vi.fn();
    render(
      <EntryCard
        entry={baseEntry}
        projects={[]}
        currentUserId={OWNER_ID}
        onOpen={vi.fn()}
        onDelete={onDelete}
        onToggleArchive={onToggleArchive}
        onEditMetadata={vi.fn()}
        onMoveEntry={vi.fn()}
      />,
    );
    choose('Archive');
    expect(onToggleArchive).toHaveBeenCalledWith(expect.objectContaining({ id: 'entry-1' }), true);
    choose('Delete');
    expect(onDelete).toHaveBeenCalledWith(expect.objectContaining({ id: 'entry-1' }));
  });
});

describe('EntryCard content', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('shows length, language and speakers', () => {
    renderCard({
      entry: makeEntry({ duration_seconds: 754.4, language: 'de', speakers: 'Ada, Grace' }),
    });
    expect(screen.getByText('12:34')).toBeInTheDocument();
    expect(screen.getByText('DE')).toBeInTheDocument();
    expect(screen.getByTitle('German')).toBeInTheDocument();
    expect(screen.getByText('Ada, Grace')).toBeInTheDocument();
  });

  it('previews the summary rather than the transcript', () => {
    const { unmount } = renderCard({});
    expect(screen.getByText('Transcript content')).toBeInTheDocument();
    unmount();

    renderCard({ entry: makeEntry({ summary: '## Summary\n\nThe team agreed on **goals**.' }) });
    expect(screen.getByText('The team agreed on goals.')).toBeInTheDocument();
    expect(screen.queryByText('Transcript content')).not.toBeInTheDocument();
  });

  it('says when it was added and by whom, if not by the viewer', () => {
    vi.useFakeTimers({ now: new Date('2026-04-03T12:00:00Z') });
    const { unmount } = renderCard({});
    expect(screen.getByText('2 hours ago')).toHaveAttribute('dateTime', '2026-04-03T10:00:00Z');
    expect(screen.queryByText(/Me/)).not.toBeInTheDocument();
    unmount();

    renderCard({ entry: makeEntry({ owner: { id: 'other', display_name: 'Grace' } }) });
    expect(screen.getByText(/· Grace/)).toBeInTheDocument();
  });

  it('shows the steps while processing and no status once ready', () => {
    const { unmount } = renderCard({});
    expect(screen.queryByText('Ready')).not.toBeInTheDocument();
    unmount();

    const link = makeEntry({ source_type: 'url', status: 'IN_PROGRESS', transcript: undefined });
    const { unmount: unmountLink } = renderCard({ entry: link });
    expect(screen.getByText('Downloading')).toBeInTheDocument();
    expect(screen.getByText(/step 2 of 3/)).toBeInTheDocument();
    unmountLink();

    renderCard({ entry: { ...link, has_audio: true } });
    expect(screen.getByText('Transcribing')).toBeInTheDocument();
    expect(screen.getByText(/step 3 of 3/)).toBeInTheDocument();
  });

  it('marks a failed entry', () => {
    renderCard({ entry: makeEntry({ status: 'ERROR', error_message: 'Download failed' }) });
    expect(screen.getByText('Error')).toBeInTheDocument();
    expect(screen.getByText('Download failed')).toBeInTheDocument();
  });
});
