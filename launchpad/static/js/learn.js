import {
    EditorView,
    basicSetup,
    python,
    Compartment,
    EditorState,
    oneDark,
} from "../vendor/codemirror/codemirror.bundle.js";

const editors = [];
const themeCompartment = new Compartment();

const lightTheme = EditorView.theme({
    "&": {
        backgroundColor: "var(--color-surface)",
        color: "var(--color-text)",
    },
});

/* Theme management */

function activeTheme() {
    return window.betaboxPreferences.activeTheme();
}

function editorTheme(theme) {
    return theme === "dark" ? oneDark : lightTheme;
}

function updateEditorThemes() {
    const theme = editorTheme(activeTheme());

    for (const editor of editors) {
        editor.dispatch({
            effects: themeCompartment.reconfigure(theme),
        });
    }
}

/* Python execution */

async function runPython(editor, button, output) {
    if (button.disabled) {
        return;
    }

    button.disabled = true;
    button.textContent = "Running...";
    output.textContent = "Running Python...";

    try {
        const response = await fetch("/api/learn/run", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                Accept: "application/json",
            },
            body: JSON.stringify({
                source: editor.state.doc.toString(),
            }),
        });

        const result = await response.json();

        if (!response.ok) {
            throw new Error(result.message || "Execution failed.");
        }

        let text = result.output || "";

        if (result.timed_out) {
            text += "\n[Execution time limit reached]";
        }

        if (result.output_limited) {
            text += "\n[Output limit reached]";
        }

        if (result.exit_code !== 0) {
            text += `\n[Exit code: ${result.exit_code}]`;
        }

        if (!text.trim()) {
            text = "[Program completed with no output]";
        }

        output.textContent = text;
    } catch (error) {
        output.textContent = error.message;
    } finally {
        button.disabled = false;
        button.textContent = "Run Code";
    }
}

/* Editor initialization */

function initializeEditor(textarea) {
    const container = document.createElement("div");

    container.classList.add("learn-editor-container");

    textarea.after(container);

    const readOnly = textarea.readOnly;

    const showLineNumbers =
        textarea.dataset.lineNumbers !== "false";

    const configuredRows = Number(textarea.rows);

    const minimumLines = Math.max(
        3,
        Math.min(
            40,
            Number.isFinite(configuredRows)
                ? configuredRows
                : 5,
        ),
    );

    const displayTheme = EditorView.theme({
        ".cm-content": {
            minHeight: `${minimumLines * 1.6 + 0.5}em`,
        },
        ".cm-gutters": {
            minHeight: `${minimumLines * 1.6 + 0.5}em`,
        },
        ".cm-lineNumbers": {
            display: showLineNumbers ? "" : "none",
        },
    });

    const editor = new EditorView({
        doc: textarea.value,
        extensions: [
            basicSetup,
            python(),
            EditorState.readOnly.of(readOnly),
            EditorView.editable.of(!readOnly),
            displayTheme,
            themeCompartment.of(editorTheme(activeTheme())),
            EditorView.updateListener.of((update) => {
                if (update.docChanged) {
                    textarea.value = update.state.doc.toString();
                }
            }),
        ],
        parent: container,
    });

    // Preserve the original source independently of student edits.
    const originalSource = editor.state.doc.toString();

    textarea.hidden = true;

    const activity = textarea.closest(".learn-activity");

    if (activity) {
        const isCurriculumEditor =
            textarea.dataset.curriculumEditor === "true";

        const runButton = isCurriculumEditor
            ? activity.querySelector('[data-action="run"]')
            : activity.querySelector("button");

        const resetButton = activity.querySelector(
            '[data-action="reset"]'
        );

        const output = activity.querySelector(".learn-output");

        const runnable =
            textarea.dataset.runnable !== "false";

        if (output) {
            output.textContent = "Ready.";
        }

        if (runButton && output && runnable) {
            runButton.addEventListener("click", async () => {
                if (resetButton) {
                    resetButton.disabled = true;
                }

                try {
                    await runPython(editor, runButton, output);
                } finally {
                    if (resetButton) {
                        resetButton.disabled = textarea.readOnly;
                    }
                }
            });

            runButton.disabled = false;
        }

        if (resetButton && !textarea.readOnly) {
            resetButton.addEventListener("click", () => {
                editor.dispatch({
                    changes: {
                        from: 0,
                        to: editor.state.doc.length,
                        insert: originalSource,
                    },
                });

                textarea.value = originalSource;

                if (output) {
                    output.textContent = "Ready.";
                }

                editor.focus();
            });

            resetButton.disabled = false;
        }
    }

    return editor;
}

/* Page initialization */

function initializeLearnPage() {
    const textareas = document.querySelectorAll("textarea.learn-editor");

    for (const textarea of textareas) {
        editors.push(initializeEditor(textarea));
    }

    document.addEventListener("betabox:theme-changed", updateEditorThemes);
}

/* Startup */

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initializeLearnPage, {
        once: true,
    });
} else {
    initializeLearnPage();
}
