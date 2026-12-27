import type { DataAnalyst } from '../agent.ts';
import type { Memory } from '../memory.ts';
import type { Warehouse } from '../warehouse.ts';

type WarehouseSummary = Awaited<ReturnType<Warehouse['summary']>> & { offline: boolean };
type Answer = Pick<Awaited<ReturnType<DataAnalyst['answer']>>, 'answer' | 'queries' | 'memories'> & {
  conversation_id?: string;
};
type Memories = Pick<Answer, 'memories'>;

function element<T extends HTMLElement = HTMLElement>(selector: string): T {
  const node = document.querySelector<T>(selector);
  if (!node) throw new Error(`Missing element: ${selector}`);
  return node;
}

let conversationId: string | undefined;
const form = element<HTMLFormElement>('#question-form');
const question = element<HTMLInputElement>('#question');
const submit = element<HTMLButtonElement>('#question-form button');
const ideas = document.querySelectorAll<HTMLButtonElement>('.idea');
const memoryStatus = element('#memory-status');

async function requestJSON<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error('The request failed. Please try again.');
  return response.json();
}

function showMemories(memories: Memory[]) {
  element('#memory-count').textContent = memories.length.toLocaleString();
  const container = element('#memories');
  container.replaceChildren();

  if (!memories.length) {
    const empty = document.createElement('p');
    empty.className = 'memory-empty';
    empty.textContent = 'No corrections saved yet.';
    container.append(empty);
    return;
  }

  memories.forEach((memory) => {
    const row = document.createElement('div');
    row.className = 'memory-item';

    const note = document.createElement('div');
    note.className = 'memory-note';
    note.textContent = memory.note;

    const scope = document.createElement('span');
    scope.className = 'memory-scope';
    scope.textContent = memory.scope;
    note.append(scope);

    const remove = document.createElement('button');
    remove.className = 'remove-memory';
    remove.type = 'button';
    remove.title = 'Remove memory';
    remove.setAttribute('aria-label', 'Remove memory');
    remove.textContent = '×';
    remove.addEventListener('click', async () => {
      remove.disabled = true;
      memoryStatus.textContent = '';
      try {
        const result = await requestJSON<Memories>(`/api/memories/${encodeURIComponent(memory.id)}`, {
          method: 'DELETE',
        });
        showMemories(result.memories);
      } catch {
        memoryStatus.textContent = 'Could not remove that memory. Please try again.';
        remove.disabled = false;
      }
    });

    row.append(note, remove);
    container.append(row);
  });
}

requestJSON<WarehouseSummary>('/api/warehouse').then((warehouse) => {
  if (warehouse.offline) {
    element('.intro').textContent = 'Offline demo. Try the three example questions to run SQLite queries on eight synthetic signups. No API calls are made.';
  }
  element('#engine').textContent = warehouse.engine;
  element('#tables').textContent = warehouse.tables.toLocaleString();
  element('#metrics').textContent = warehouse.metrics.toLocaleString();
  element('#memory-count').textContent = warehouse.memories.toLocaleString();
}).catch(() => {
  element('#engine').textContent = 'Unavailable';
  for (const id of ['#tables', '#metrics', '#memory-count']) element(id).textContent = '-';
});
requestJSON<Memories>('/api/memories').then((result) => showMemories(result.memories)).catch(() => {
  memoryStatus.textContent = 'Could not load saved memories. Refresh to try again.';
});

ideas.forEach((button) => button.addEventListener('click', () => {
  question.value = button.textContent.trim();
  form.requestSubmit();
}));

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (submit.disabled) return;
  const answer = element('#answer');
  const sql = element('#sql');
  submit.disabled = true;
  for (const button of ideas) button.disabled = true;
  answer.textContent = 'Finding relevant tables and checking the numbers...';
  sql.textContent = '';

  try {
    const result = await requestJSON<Answer>('/api/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: question.value, conversation_id: conversationId }),
    });
    conversationId = result.conversation_id;
    answer.textContent = result.answer;
    const queries = result.queries;
    sql.textContent = queries.length ? `SQL executed:\n${queries.join('\n\n')}` : '';
    showMemories(result.memories);
  } catch {
    answer.textContent = 'The analyst could not finish. If the server restarted, reload this page to start a new conversation.';
  } finally {
    submit.disabled = false;
    for (const button of ideas) button.disabled = false;
  }
});

element('#memory-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const input = element<HTMLInputElement>('#memory');
  const save = element<HTMLButtonElement>('#memory-form button');
  save.disabled = true;
  memoryStatus.textContent = '';
  try {
    await requestJSON('/api/memories', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ note: input.value, scope: 'team' }),
    });
    input.value = '';
    const result = await requestJSON<Memories>('/api/memories');
    showMemories(result.memories);
  } catch {
    memoryStatus.textContent = 'Could not save or refresh memories. Check the list before retrying.';
  } finally {
    save.disabled = false;
  }
});
