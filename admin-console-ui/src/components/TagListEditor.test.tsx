// Tests for TagListEditor shared component
// Verifies chip rendering, add, remove, Enter key, and duplicate prevention

import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import TagListEditor from './TagListEditor';

describe('TagListEditor', () => {
  it('renders existing tags as chips', () => {
    render(<TagListEditor tags={['alpha', 'beta']} onChange={vi.fn()} />);
    expect(screen.getByText('alpha')).toBeInTheDocument();
    expect(screen.getByText('beta')).toBeInTheDocument();
  });

  it('renders remove buttons for each chip', () => {
    render(<TagListEditor tags={['alpha']} onChange={vi.fn()} />);
    expect(screen.getByRole('button', { name: /remove alpha/i })).toBeInTheDocument();
  });

  it('calls onChange with new tag when add button clicked', async () => {
    const handleChange = vi.fn();
    render(<TagListEditor tags={[]} onChange={handleChange} />);

    const input = screen.getByRole('textbox');
    await userEvent.type(input, 'new-tag');
    await userEvent.click(screen.getByRole('button', { name: /add/i }));

    expect(handleChange).toHaveBeenCalledWith(['new-tag']);
  });

  it('calls onChange with new tag when Enter key pressed', async () => {
    const handleChange = vi.fn();
    render(<TagListEditor tags={[]} onChange={handleChange} />);

    const input = screen.getByRole('textbox');
    await userEvent.type(input, 'enter-tag{Enter}');

    expect(handleChange).toHaveBeenCalledWith(['enter-tag']);
  });

  it('clears the input after adding a tag', async () => {
    const handleChange = vi.fn();
    render(<TagListEditor tags={[]} onChange={handleChange} />);

    const input = screen.getByRole('textbox');
    await userEvent.type(input, 'cleared{Enter}');

    expect(input).toHaveValue('');
  });

  it('does not add a duplicate tag', async () => {
    const handleChange = vi.fn();
    render(<TagListEditor tags={['duplicate']} onChange={handleChange} />);

    const input = screen.getByRole('textbox');
    await userEvent.type(input, 'duplicate{Enter}');

    expect(handleChange).not.toHaveBeenCalled();
  });

  it('does not add an empty string tag', async () => {
    const handleChange = vi.fn();
    render(<TagListEditor tags={[]} onChange={handleChange} />);

    const input = screen.getByRole('textbox');
    await userEvent.type(input, '{Enter}');

    expect(handleChange).not.toHaveBeenCalled();
  });

  it('calls onChange without removed tag when remove button clicked', async () => {
    const handleChange = vi.fn();
    render(<TagListEditor tags={['keep', 'remove-me']} onChange={handleChange} />);

    await userEvent.click(screen.getByRole('button', { name: /remove remove-me/i }));

    expect(handleChange).toHaveBeenCalledWith(['keep']);
  });

  it('hides the input when isDisabled=true (add input is not rendered)', () => {
    render(<TagListEditor tags={[]} onChange={vi.fn()} isDisabled={true} />);
    // Component omits the input entirely when disabled; verify it is absent
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });

  it('renders optional inputLabel when provided', () => {
    render(<TagListEditor tags={[]} onChange={vi.fn()} inputLabel="My Label" />);
    expect(screen.getByLabelText('My Label')).toBeInTheDocument();
  });
});
