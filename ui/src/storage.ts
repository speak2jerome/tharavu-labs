// What the Studio remembers in the browser (theme, panel widths, the open chat, …) is stored under "tharavu.<name>".
// Before 0.5 the keys began with "localda." (the platform's working name). Move what an older Studio left there,
// once, before anything reads it. A browser that refuses storage (a private window) is left alone.
export function moveOldStorage(storage: Storage = window.localStorage): number {
  let moved = 0;
  try {
    const old: string[] = [];
    for (let i = 0; i < storage.length; i++) {
      const k = storage.key(i);
      if (k && k.startsWith("localda.")) old.push(k);
    }
    for (const k of old) {
      const next = "tharavu." + k.slice("localda.".length);
      const v = storage.getItem(k);
      if (v !== null && storage.getItem(next) === null) {
        storage.setItem(next, v);
        moved++;
      }
      storage.removeItem(k);
    }
  } catch {
    // storage is not available: nothing to move
  }
  return moved;
}
