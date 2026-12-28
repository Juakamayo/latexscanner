import { closeBrackets, closeBracketsKeymap } from "@codemirror/autocomplete";
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import {
  HighlightStyle,
  StreamLanguage,
  bracketMatching,
  syntaxHighlighting,
} from "@codemirror/language";
import { stex } from "@codemirror/legacy-modes/mode/stex";
import { lintGutter } from "@codemirror/lint";
import { highlightSelectionMatches, search, searchKeymap } from "@codemirror/search";
import { EditorState, type Extension } from "@codemirror/state";
import {
  EditorView,
  drawSelection,
  highlightActiveLine,
  highlightActiveLineGutter,
  keymap,
  lineNumbers,
} from "@codemirror/view";
import { tags } from "@lezer/highlight";
import { doubtsExtension } from "./doubts";

const colors = HighlightStyle.define([
  { tag: [tags.tagName, tags.keyword, tags.macroName], color: "#7cc7ff" },
  { tag: [tags.atom, tags.string], color: "#b8dba0" },
  { tag: tags.number, color: "#d9b8f0" },
  { tag: [tags.bracket, tags.operator], color: "#93a3b8" },
  { tag: tags.comment, color: "#8593a6", fontStyle: "italic" },
]);

const theme = EditorView.theme(
  {
    "&": { height: "100%", backgroundColor: "#1c2430", color: "#e8edf4", fontSize: "13px" },
    ".cm-scroller": {
      fontFamily: 'ui-monospace, "Cascadia Code", "SFMono-Regular", Consolas, monospace',
      lineHeight: "1.65",
    },
    ".cm-content": { caretColor: "#ffffff" },
    ".cm-cursor": { borderLeftColor: "#ffffff" },
    ".cm-gutters": { backgroundColor: "#18202b", color: "#75849a", border: "none" },
    ".cm-activeLine": { backgroundColor: "rgba(255, 255, 255, 0.045)" },
    ".cm-activeLineGutter": { backgroundColor: "rgba(255, 255, 255, 0.07)" },
    "&.cm-focused .cm-selectionBackground, .cm-selectionBackground": {
      backgroundColor: "rgba(105, 160, 230, 0.4) !important",
    },
    ".cm-panels": { backgroundColor: "#18202b", color: "#e8edf4" },
    ".cm-tooltip": { backgroundColor: "#fffdf8", color: "#1b2432", border: "1px solid #c9c0ae" },
  },
  { dark: true },
);

const phrases = EditorState.phrases.of({
  Find: "Buscar",
  Replace: "Reemplazar",
  next: "siguiente",
  previous: "anterior",
  all: "todos",
  "match case": "mayúsculas",
  "by word": "palabra",
  regexp: "expresión",
  replace: "reemplazar",
  "replace all": "reemplazar todos",
  close: "cerrar",
  "current match": "coincidencia actual",
  "replaced $ matches": "$ reemplazos",
  "replaced match on line $": "reemplazo en la línea $",
  "on line": "en la línea",
});

export function latexSetup(compile: () => void): Extension {
  const run = () => {
    compile();
    return true;
  };
  return [
    // First, so that no other shortcut takes these keys.
    keymap.of([
      { key: "Mod-Enter", run },
      { key: "Mod-s", run, preventDefault: true },
    ]),
    lineNumbers(),
    highlightActiveLineGutter(),
    lintGutter(),
    history(),
    drawSelection(),
    bracketMatching(),
    closeBrackets(),
    highlightActiveLine(),
    highlightSelectionMatches(),
    search({ top: true }),
    phrases,
    StreamLanguage.define(stex),
    syntaxHighlighting(colors),
    theme,
    EditorView.lineWrapping,
    EditorView.contentAttributes.of({ "aria-label": "Código LaTeX", spellcheck: "false" }),
    doubtsExtension,
    keymap.of([
      ...closeBracketsKeymap,
      ...defaultKeymap,
      ...searchKeymap,
      ...historyKeymap,
      indentWithTab,
    ]),
  ];
}
