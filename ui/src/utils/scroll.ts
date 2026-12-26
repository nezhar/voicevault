// scrollIntoView also scrolls every ancestor, the page included: a panel on the
// entry page would drag the whole page along. These move only the container.

const scrollContainerTo = (container: HTMLElement, top: number) => {
  if (typeof container.scrollTo === 'function') {
    container.scrollTo({ top, behavior: 'smooth' });
  } else {
    container.scrollTop = top;
  }
};

/** Scroll `container` so that `element`, one of its descendants, sits in its middle. */
export const centerWithin = (container: HTMLElement | null, element: HTMLElement | null) => {
  if (!container || !element) return;
  const box = container.getBoundingClientRect();
  const target = element.getBoundingClientRect();
  const offset = target.top - box.top - (box.height - target.height) / 2;
  scrollContainerTo(container, container.scrollTop + offset);
};

/** Scroll `container` to its end. */
export const scrollToEnd = (container: HTMLElement | null) => {
  if (container) scrollContainerTo(container, container.scrollHeight);
};
