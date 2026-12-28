import { invertedEffects } from "@codemirror/commands";
import { StateEffect, StateField, type EditorState, type Extension } from "@codemirror/state";
import { Decoration, EditorView, type DecorationSet } from "@codemirror/view";
import type { DoubtInfo } from "../types";

/** Doubts of the document, whose positions follow every change of the text. */

const setDoubts = StateEffect.define<DoubtInfo[]>();
const removeDoubt = StateEffect.define<{ from: number; to: number }>({
  map: (range, change) => ({ from: change.mapPos(range.from), to: change.mapPos(range.to) }),
});
const restoreDoubts = StateEffect.define<DoubtInfo[]>({
  map: (doubts, change) =>
    doubts.map((doubt) => ({
      ...doubt,
      start: change.mapPos(doubt.start, 1),
      end: change.mapPos(doubt.end, -1),
    })),
});

function decorate(doubt: DoubtInfo) {
  return Decoration.mark({
    class: `cm-doubt cm-doubt--${doubt.level}`,
    attributes: { title: doubt.reason },
    doubt,
  });
}

function ranges(doubts: DoubtInfo[], length: number) {
  return doubts
    .filter((doubt) => doubt.start < doubt.end && doubt.end <= length)
    .map((doubt) => decorate(doubt).range(doubt.start, doubt.end));
}

const doubtsField = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update(marks, transaction) {
    let next = marks;
    if (transaction.docChanged) {
      // Whoever rewrites a doubtful part has already checked it.
      const touched: Array<[number, number]> = [];
      transaction.changes.iterChangedRanges((from, to) => touched.push([from, to]));
      next = next
        .update({ filter: (from, to) => !touched.some(([a, b]) => a < to && b > from) })
        .map(transaction.changes);
    }
    for (const effect of transaction.effects) {
      if (effect.is(setDoubts)) {
        next = Decoration.set(ranges(effect.value, transaction.newDoc.length), true);
      } else if (effect.is(removeDoubt)) {
        const { from, to } = effect.value;
        next = next.update({ filter: (start, end) => start !== from || end !== to });
      } else if (effect.is(restoreDoubts)) {
        next = next.update({
          add: ranges(effect.value, transaction.newDoc.length),
          sort: true,
        });
      }
    }
    return next;
  },
  provide: (field) => EditorView.decorations.from(field),
});

export function listDoubts(state: EditorState): DoubtInfo[] {
  const found: DoubtInfo[] = [];
  state.field(doubtsField).between(0, state.doc.length, (from, to, mark) => {
    const doubt = (mark.spec as { doubt: DoubtInfo }).doubt;
    found.push({ ...doubt, start: from, end: to });
  });
  return found;
}

/** Undoing a change also brings back the doubts that it resolved. */
const undoDoubts = invertedEffects.of((transaction) => {
  const after = new Set(
    listDoubts(transaction.state).map((doubt) => `${doubt.start}:${doubt.end}`),
  );
  const lost = listDoubts(transaction.startState).filter((doubt) => {
    const start = transaction.changes.mapPos(doubt.start, 1);
    const end = transaction.changes.mapPos(doubt.end, -1);
    return !after.has(`${start}:${end}`);
  });
  const replaced = transaction.effects.some((effect) => effect.is(setDoubts));
  return lost.length > 0 && !replaced ? [restoreDoubts.of(lost)] : [];
});

export const doubtsExtension: Extension = [doubtsField, undoDoubts];

export function loadDoubts(view: EditorView, doubts: DoubtInfo[]): void {
  view.dispatch({ effects: setDoubts.of(doubts) });
}

export function dismissDoubt(view: EditorView, doubt: DoubtInfo): void {
  view.dispatch({ effects: removeDoubt.of({ from: doubt.start, to: doubt.end }) });
}

export function replaceDoubt(view: EditorView, doubt: DoubtInfo, text: string): void {
  // The comment with the automatic reading has no use once the text is written.
  const line = view.state.doc.lineAt(doubt.start);
  const above = line.number > 1 ? view.state.doc.line(line.number - 1) : null;
  const from =
    above && line.from === doubt.start && above.text.startsWith("% Manuscrito;")
      ? above.from
      : doubt.start;
  // Reading handwriting is a guess: it stays marked until someone corrects it.
  const guess: DoubtInfo = {
    ...doubt,
    start: from,
    end: from + text.length,
    level: "error",
    reason: "Lectura automática de un manuscrito, sin verificar: corrígela.",
    suggestion: null,
  };
  view.dispatch({
    changes: { from, to: doubt.end, insert: text },
    effects: doubt.level === "handwriting" ? restoreDoubts.of([guess]) : [],
    selection: { anchor: from, head: from + text.length },
    scrollIntoView: true,
  });
  view.focus();
}
