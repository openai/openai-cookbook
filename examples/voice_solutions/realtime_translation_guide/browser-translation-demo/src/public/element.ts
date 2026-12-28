export function element<T extends HTMLElement = HTMLElement>(id: string) {
  const result = document.querySelector<T>(`#${id}`);
  if (!result) throw new Error(`Missing element #${id}`);
  return result;
}
