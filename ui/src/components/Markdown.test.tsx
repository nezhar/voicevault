import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Markdown } from './Markdown';

describe('Markdown', () => {
  it('describes images instead of loading them', () => {
    const { container } = render(
      <Markdown>
        {
          'Done ![status](https://elsewhere.test/p.png?d=figures)\n\n![][x]\n\n[x]: https://elsewhere.test/y.png'
        }
      </Markdown>,
    );

    expect(container.querySelector('img')).toBeNull();
    expect(container.innerHTML).not.toContain('elsewhere.test');
    expect(screen.getByText('[Image: status]')).toBeInTheDocument();
    expect(screen.getByText('[Image]')).toBeInTheDocument();
  });

  it('opens links in a new tab, with the address visible and no referrer', () => {
    render(<Markdown>{'See [the notes](https://example.com/notes)'}</Markdown>);

    const link = screen.getByRole('link', { name: 'the notes' });
    expect(link).toHaveAttribute('href', 'https://example.com/notes');
    expect(link).toHaveAttribute('title', 'https://example.com/notes');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('drops script addresses', () => {
    render(<Markdown>{'[click](javascript:alert(1))'}</Markdown>);

    expect(screen.getByText('click').getAttribute('href') ?? '').not.toContain('javascript');
  });
});
