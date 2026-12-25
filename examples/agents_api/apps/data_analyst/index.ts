type Memory = { id: string; note: string; scope: string };
type MemoryList = { memories: Memory[] };
type Warehouse = { engine: string; tables: number; metrics: number; memories: number };
type Answer = {
  conversation_id: string;
  answer?: string;
  detail?: string;
  queries?: string[];
  memories?: Memory[];
};

let conversationId: string | undefined;
let busy = false;
const form = document.querySelector<HTMLFormElement>('#question-form');
const question = document.querySelector<HTMLInputElement>('#question');
const memoryStatus = document.querySelector('#memory-status');

async function requestJSON<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error('The request failed. Please try again.');
  return response.json();
}

function showMemories(memories: Memory[]) {
  document.querySelector('#memory-count').textContent = memories.length.toLocaleString();
  const container = document.querySelector('#memories');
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
    remove.innerHTML = '&times;';
    remove.addEventListener('click', async () => {
      remove.disabled = true;
      memoryStatus.textContent = '';
      try {
        const result = await requestJSON<MemoryList>(`/api/memories/${encodeURIComponent(memory.id)}`, {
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

requestJSON<Warehouse>('/api/warehouse').then((warehouse) => {
  document.querySelector('#engine').textContent = warehouse.engine;
  document.querySelector('#tables').textContent = warehouse.tables.toLocaleString();
  document.querySelector('#metrics').textContent = warehouse.metrics.toLocaleString();
  document.querySelector('#memory-count').textContent = warehouse.memories.toLocaleString();
}).catch(() => {
  document.querySelector('#engine').textContent = 'Unavailable';
  for (const id of ['tables', 'metrics', 'memory-count']) document.getElementById(id).textContent = '-';
});
requestJSON<MemoryList>('/api/memories').then((result) => showMemories(result.memories)).catch(() => {
  memoryStatus.textContent = 'Could not load saved memories. Refresh to try again.';
});

document.querySelectorAll<HTMLButtonElement>('.idea').forEach((button) => button.addEventListener('click', () => {
  question.value = button.textContent;
  form.requestSubmit();
}));

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (busy) return;
  busy = true;
  const submit = form.querySelector<HTMLButtonElement>('button[type="submit"]');
  const answer = document.querySelector('#answer');
  submit.disabled = true;
  document.querySelectorAll<HTMLButtonElement>('.idea').forEach((button) => { button.disabled = true; });
  answer.textContent = 'Finding relevant tables and checking the numbers...';
  document.querySelector('#sql').textContent = '';

  try {
    const result = await requestJSON<Answer>('/api/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: question.value, conversation_id: conversationId }),
    });
    conversationId = result.conversation_id;
    answer.textContent = result.answer || result.detail || 'Something went wrong.';
    const queries = result.queries || [];
    document.querySelector('#sql').textContent = queries.length ? `SQL executed:\n${queries.join('\n\n')}` : '';
    if (result.memories) showMemories(result.memories);
  } catch {
    answer.textContent = 'The analyst could not finish. If the server restarted, reload this page to start a new conversation.';
  } finally {
    busy = false;
    submit.disabled = false;
    document.querySelectorAll<HTMLButtonElement>('.idea').forEach((button) => { button.disabled = false; });
  }
});

document.querySelector('#memory-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const input = document.querySelector<HTMLInputElement>('#memory');
  const submit = (event.currentTarget as HTMLFormElement).querySelector('button');
  submit.disabled = true;
  memoryStatus.textContent = '';
  try {
    await requestJSON<MemoryList>('/api/memories', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ note: input.value, scope: 'team' }),
    });
    input.value = '';
    const result = await requestJSON<MemoryList>('/api/memories');
    showMemories(result.memories);
  } catch {
    memoryStatus.textContent = 'Could not save or refresh memories. Check the list before retrying.';
  } finally {
    submit.disabled = false;
  }
});
