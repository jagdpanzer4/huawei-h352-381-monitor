import { describe, expect, it, vi } from 'vitest';
import { TabSession } from '../../frontend/src/session';

function storage() {
  const values = new Map<string, string>();
  return {
    getItem: vi.fn((key: string) => values.get(key) ?? null),
    setItem: vi.fn((key: string, value: string) => { values.set(key, value); }),
    removeItem: vi.fn((key: string) => { values.delete(key); }),
  };
}

describe('tab authentication session', () => {
  it('only persists verified tokens, restores them and clears on disconnect', () => {
    const saved = storage();
    const session = new TabSession(() => saved);
    session.begin('test-token');
    expect(new TabSession(() => saved).restore()).toBeNull();
    session.confirm();
    expect(new TabSession(() => saved).restore()).toBe('test-token');
    session.clear();
    expect(new TabSession(() => saved).restore()).toBeNull();
  });

  it('does not save a pending token after the session is cleared', () => {
    const saved = storage();
    const session = new TabSession(() => saved);
    session.begin('rejected-token');
    session.clear();
    session.confirm();
    expect(session.restore()).toBeNull();
  });

  it('surfaces browser storage failures', () => {
    const session = new TabSession(() => { throw new Error('storage blocked'); });
    expect(() => session.restore()).toThrow('storage blocked');
    session.begin('test-token');
    expect(() => session.confirm()).toThrow('storage blocked');
    expect(() => session.clear()).toThrow('storage blocked');
  });
});
