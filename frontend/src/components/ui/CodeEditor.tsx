import { useEffect, useRef } from "react";
import { Compartment, EditorState, type Extension } from "@codemirror/state";
import {
  EditorView,
  drawSelection,
  highlightActiveLine,
  highlightActiveLineGutter,
  keymap,
  lineNumbers,
} from "@codemirror/view";
import { closeBrackets, closeBracketsKeymap } from "@codemirror/autocomplete";
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import { bracketMatching, indentOnInput, indentUnit } from "@codemirror/language";
import { python } from "@codemirror/lang-python";
import { cpp } from "@codemirror/lang-cpp";
import { java } from "@codemirror/lang-java";
import { javascript } from "@codemirror/lang-javascript";
import { oneDark } from "@codemirror/theme-one-dark";

export type EditorLanguage = "python" | "c" | "cpp" | "java" | "javascript";

export interface CodeEditorProps {
  value: string;
  onChange: (value: string) => void;
  language: EditorLanguage | string;
  fontSize: number;
  tabSize: number;
  wordWrap: boolean;
  onCursorChange?: (pos: { line: number; col: number }) => void;
  ariaLabel?: string;
}

function languageExtension(language: string): Extension {
  switch (language) {
    case "python":
      return python();
    case "java":
      return java();
    case "javascript":
      return javascript();
    // The cpp package highlights C as well.
    default:
      return cpp();
  }
}

export default function CodeEditor({
  value,
  onChange,
  language,
  fontSize,
  tabSize,
  wordWrap,
  onCursorChange,
  ariaLabel = "Code editor",
}: CodeEditorProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const viewRef = useRef<EditorView | null>(null);
  const languageCompartment = useRef(new Compartment());
  // Callbacks live in refs so the editor is created once and never rebuilt on re-render.
  const onChangeRef = useRef(onChange);
  const onCursorRef = useRef(onCursorChange);
  onChangeRef.current = onChange;
  onCursorRef.current = onCursorChange;

  useEffect(() => {
    if (!hostRef.current) return;
    const state = EditorState.create({
      doc: value,
      extensions: [
        lineNumbers(),
        highlightActiveLineGutter(),
        highlightActiveLine(),
        drawSelection(),
        history(),
        indentOnInput(),
        bracketMatching(),
        closeBrackets(),
        keymap.of([...closeBracketsKeymap, ...defaultKeymap, ...historyKeymap, indentWithTab]),
        EditorState.tabSize.of(tabSize),
        indentUnit.of(" ".repeat(tabSize)),
        wordWrap ? EditorView.lineWrapping : [],
        oneDark,
        EditorView.theme({
          "&": { backgroundColor: "#020617", fontSize: `${fontSize}px`, height: "100%" },
          ".cm-scroller": { fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace", lineHeight: "1.6" },
          ".cm-gutters": { backgroundColor: "#020617", border: "none" },
          "&.cm-focused": { outline: "none" },
        }),
        EditorView.contentAttributes.of({ "aria-label": ariaLabel, spellcheck: "false" }),
        languageCompartment.current.of(languageExtension(language)),
        EditorView.updateListener.of((update) => {
          if (update.docChanged) onChangeRef.current(update.state.doc.toString());
          if (update.docChanged || update.selectionSet) {
            const head = update.state.selection.main.head;
            const line = update.state.doc.lineAt(head);
            onCursorRef.current?.({ line: line.number, col: head - line.from + 1 });
          }
        }),
      ],
    });
    const view = new EditorView({ state, parent: hostRef.current });
    viewRef.current = view;
    return () => {
      view.destroy();
      viewRef.current = null;
    };
    // Settings come from cached preferences that only change on reload, so the view is built once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    viewRef.current?.dispatch({
      effects: languageCompartment.current.reconfigure(languageExtension(language)),
    });
  }, [language]);

  // Reset or a starter swap changes the value from outside; typing already matches the doc.
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const current = view.state.doc.toString();
    if (current !== value) {
      view.dispatch({ changes: { from: 0, to: current.length, insert: value } });
    }
  }, [value]);

  // Fills whatever box the parent gives it; the parent owns the height.
  return <div ref={hostRef} className="h-full w-full overflow-hidden bg-slate-950" />;
}
