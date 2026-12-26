import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ActionMenu } from './Menu';

describe('ActionMenu', () => {
  it('renders nothing without items', () => {
    const { container } = render(<ActionMenu label="Actions" items={[false, 'divider', null]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('keeps only the dividers that separate items', () => {
    render(
      <ActionMenu
        label="Actions"
        items={[
          'divider',
          { label: 'One', onSelect: vi.fn() },
          'divider',
          false,
          'divider',
          { label: 'Two', onSelect: vi.fn() },
          'divider',
        ]}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Actions' }));
    expect(screen.getAllByRole('menuitem')).toHaveLength(2);
    expect(screen.getAllByRole('separator')).toHaveLength(1);
  });

  it('runs an item and closes, but not a disabled one', () => {
    const run = vi.fn();
    const blocked = vi.fn();
    render(
      <ActionMenu
        label="Actions"
        items={[
          { label: 'Run', onSelect: run },
          { label: 'Blocked', onSelect: blocked, disabled: true },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Actions' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Blocked' }));
    expect(blocked).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('menuitem', { name: 'Run' }));
    expect(run).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  it('works from the keyboard: arrows, Home, End, Escape back to the button', () => {
    render(
      <ActionMenu
        label="Actions"
        items={[
          { label: 'One', onSelect: vi.fn() },
          { label: 'Skipped', onSelect: vi.fn(), disabled: true },
          { label: 'Two', onSelect: vi.fn() },
          { label: 'Three', onSelect: vi.fn() },
        ]}
      />,
    );
    const button = screen.getByRole('button', { name: 'Actions' });
    const item = (name: string) => screen.getByRole('menuitem', { name });
    expect(button).toHaveAttribute('aria-haspopup', 'menu');

    fireEvent.keyDown(button, { key: 'ArrowDown' });
    expect(button).toHaveAttribute('aria-expanded', 'true');
    expect(item('One')).toHaveFocus();
    fireEvent.keyDown(item('One'), { key: 'ArrowDown' });
    expect(item('Two')).toHaveFocus();
    fireEvent.keyDown(item('Two'), { key: 'End' });
    expect(item('Three')).toHaveFocus();
    fireEvent.keyDown(item('Three'), { key: 'ArrowDown' });
    expect(item('One')).toHaveFocus();
    fireEvent.keyDown(item('One'), { key: 'ArrowUp' });
    expect(item('Three')).toHaveFocus();
    fireEvent.keyDown(item('Three'), { key: 'Home' });
    expect(item('One')).toHaveFocus();

    fireEvent.keyDown(item('One'), { key: 'Escape' });
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(button).toHaveFocus();

    fireEvent.keyDown(button, { key: 'ArrowUp' });
    expect(item('Three')).toHaveFocus();
  });

  it('closes on a click outside or when focus leaves it', () => {
    render(
      <>
        <button type="button">Elsewhere</button>
        <ActionMenu label="Actions" items={[{ label: 'One', onSelect: vi.fn() }]} />
      </>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Actions' }));
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Actions' }));
    expect(screen.getByRole('menuitem', { name: 'One' })).toHaveFocus();
    act(() => screen.getByRole('button', { name: 'Elsewhere' }).focus());
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });
});
