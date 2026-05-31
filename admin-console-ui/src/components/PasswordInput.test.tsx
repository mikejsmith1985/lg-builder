// Tests for PasswordInput shared component
// Verifies masked input, show/hide toggle, and basic rendering

import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import PasswordInput from './PasswordInput';

describe('PasswordInput', () => {
  it('renders as type="password" by default', () => {
    render(<PasswordInput id="pw" value="" onChange={vi.fn()} />);
    const input = document.getElementById('pw') as HTMLInputElement;
    expect(input).toBeTruthy();
    expect(input.type).toBe('password');
  });

  it('shows value in masked form initially', () => {
    render(<PasswordInput id="pw" value="my-secret" onChange={vi.fn()} />);
    const input = document.getElementById('pw') as HTMLInputElement;
    expect(input).toBeTruthy();
    expect(input.type).toBe('password');
  });

  it('clicking toggle shows the password', async () => {
    render(<PasswordInput id="pw" value="my-secret" onChange={vi.fn()} />);
    const toggleButton = screen.getByRole('button');
    await userEvent.click(toggleButton);
    const input = document.getElementById('pw') as HTMLInputElement;
    expect(input.type).toBe('text');
  });

  it('clicking toggle twice hides the password again', async () => {
    render(<PasswordInput id="pw" value="my-secret" onChange={vi.fn()} />);
    const toggleButton = screen.getByRole('button');
    await userEvent.click(toggleButton);
    await userEvent.click(toggleButton);
    const input = document.getElementById('pw') as HTMLInputElement;
    expect(input.type).toBe('password');
  });

  it('calls onChange when user types', async () => {
    const handleChange = vi.fn();
    render(<PasswordInput id="pw" value="" onChange={handleChange} />);
    const input = document.getElementById('pw') as HTMLInputElement;
    await userEvent.type(input, 'secret');
    expect(handleChange).toHaveBeenCalled();
  });

  it('renders custom placeholder', () => {
    render(
      <PasswordInput
        id="pw"
        value=""
        onChange={vi.fn()}
        placeholder="Saved — enter new value to change"
      />
    );
    const input = document.getElementById('pw') as HTMLInputElement;
    expect(input.placeholder).toBe('Saved — enter new value to change');
  });

  it('is disabled when isDisabled=true', () => {
    render(<PasswordInput id="pw" value="" onChange={vi.fn()} isDisabled={true} />);
    const input = document.getElementById('pw') as HTMLInputElement;
    expect(input).toBeDisabled();
  });

  it('renders required attribute when isRequired=true', () => {
    render(<PasswordInput id="pw" value="" onChange={vi.fn()} isRequired={true} />);
    const input = document.getElementById('pw') as HTMLInputElement;
    expect(input).toBeRequired();
  });
});
