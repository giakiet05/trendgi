import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Link, MemoryRouter, useLocation, useNavigate } from 'react-router';
import { RecordCard, RecordRow } from './records';

/** Expose navigation and history without replacing the real router behavior. */
function Location() {
  const location = useLocation(), navigate = useNavigate();
  return <><output data-testid="location">{location.pathname}</output><button onClick={() => navigate(-1)}>Back</button></>;
}

/** Mount a navigable table with independent embedded actions and links. */
function mountRow(action = vi.fn()) {
  render(<MemoryRouter initialEntries={['/list']}><Location/><table><tbody><RecordRow to="/detail"><td><Link to="/detail">Record title</Link></td><td><span>Status</span></td><td><button onClick={action}>Run</button><button disabled>Disabled</button></td><td><Link to="/related">Related topic</Link></td><td><input aria-label="Choose record" type="checkbox"/></td></RecordRow></tbody></table></MemoryRouter>);
  return action;
}

afterEach(() => vi.restoreAllMocks());

describe('record navigation', () => {
  it('opens details when clicking a noninteractive table cell', async () => {
    mountRow();
    await userEvent.click(screen.getByText('Status'));
    expect(screen.getByTestId('location')).toHaveTextContent('/detail');
  });

  it('keeps native keyboard links and does not navigate twice on a title click', async () => {
    mountRow();
    const user = userEvent.setup();
    screen.getByRole('link', { name: 'Record title' }).focus();
    await user.keyboard('{Enter}');
    expect(screen.getByTestId('location')).toHaveTextContent('/detail');
    await user.click(screen.getByRole('button', { name: 'Back' }));
    expect(screen.getByTestId('location')).toHaveTextContent('/list');
  });

  it('leaves embedded buttons, disabled controls, checkboxes and related links independent', async () => {
    const action = mountRow(), user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Run' }));
    expect(action).toHaveBeenCalledOnce();
    await user.click(screen.getByRole('button', { name: 'Disabled' }));
    await user.click(screen.getByRole('checkbox'));
    expect(screen.getByRole('checkbox')).toBeChecked();
    expect(screen.getByTestId('location')).toHaveTextContent('/list');
    await user.click(screen.getByRole('link', { name: 'Related topic' }));
    expect(screen.getByTestId('location')).toHaveTextContent('/related');
  });

  it('does not hijack modified clicks, secondary buttons or selected text', () => {
    mountRow();
    for (const options of [{ ctrlKey: true }, { metaKey: true }, { shiftKey: true }, { altKey: true }, { button: 1 }, { button: 2 }]) {
      fireEvent.click(screen.getByText('Status'), options);
      expect(screen.getByTestId('location')).toHaveTextContent('/list');
    }
    vi.spyOn(window, 'getSelection').mockReturnValue({ toString: () => 'Selected text' } as Selection);
    fireEvent.click(screen.getByText('Status'));
    expect(screen.getByTestId('location')).toHaveTextContent('/list');
  });

  it('opens local editors once through either a row click or its keyboard button', async () => {
    const open = vi.fn(), user = userEvent.setup();
    render(<MemoryRouter><table><tbody><RecordRow onOpen={open}><td><button onClick={open}>Seed name</button></td><td>Publisher ID</td></RecordRow></tbody></table></MemoryRouter>);
    await user.click(screen.getByText('Publisher ID'));
    expect(open).toHaveBeenCalledTimes(1);
    screen.getByRole('button', { name: 'Seed name' }).focus();
    await user.keyboard('{Enter}');
    expect(open).toHaveBeenCalledTimes(2);
  });

  it('opens card details without overriding external links or cancelled clicks', async () => {
    const source = vi.fn(), user = userEvent.setup();
    render(<MemoryRouter initialEntries={['/list']}><Location/><RecordCard to="/detail"><Link to="/detail">Card title</Link><p>Card description</p><a href="https://example.org" onClick={event => { event.preventDefault(); source(); }}>Source website</a><span onClick={event => event.preventDefault()}>Cancelled click</span></RecordCard></MemoryRouter>);
    await user.click(screen.getByRole('link', { name: 'Source website' }));
    await user.click(screen.getByText('Cancelled click'));
    expect(source).toHaveBeenCalledOnce();
    expect(screen.getByTestId('location')).toHaveTextContent('/list');
    await user.click(screen.getByText('Card description'));
    expect(screen.getByTestId('location')).toHaveTextContent('/detail');
  });
});
