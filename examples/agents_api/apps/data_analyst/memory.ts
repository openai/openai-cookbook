import { randomUUID } from 'node:crypto';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';

export type Memory = {
  id: string;
  note: string;
  scope: 'personal' | 'team';
  user_id: string;
  created_at: string;
};

export function relevant(record: object | string, query: string) {
  const terms = query.toLowerCase().match(/[a-z0-9_]{3,}/g) ?? [];
  const text = typeof record === 'string' ? record : JSON.stringify(record);
  const lower = text.toLowerCase();
  return !terms.length || terms.some(term => lower.includes(term));
}

export class MemoryStore {
  readonly path: string;

  constructor(path: string) {
    this.path = path;
  }

  private read(): Memory[] {
    return existsSync(this.path) ? JSON.parse(readFileSync(this.path, 'utf8')) : [];
  }

  private write(notes: Memory[]) {
    writeFileSync(this.path, JSON.stringify(notes, null, 2) + '\n', { mode: 0o600 });
  }

  list(user = 'analyst') {
    return this.read().filter(note => note.scope === 'team' || note.user_id === user);
  }

  search(query: string, user = 'analyst') {
    return this.list(user).filter(memory => relevant(memory.note, query)).slice(0, 10);
  }

  save(text: string, scope: Memory['scope'] = 'personal', user = 'analyst') {
    const note = text.trim();
    if (!note) throw new Error('A saved memory must contain a note.');
    const memory = {
      id: randomUUID().replaceAll('-', ''), note, scope, user_id: user,
      created_at: new Date().toISOString(),
    };
    this.write([...this.read(), memory]);
    return { status: 'saved', memory };
  }

  delete(id: string, user = 'analyst') {
    if (!this.list(user).some(memory => memory.id === id)) return false;
    this.write(this.read().filter(memory => memory.id !== id));
    return true;
  }
}
