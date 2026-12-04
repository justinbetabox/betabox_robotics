import {
    EditorView,
    basicSetup,
    python,
    Compartment,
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

    const editor = new EditorView({
        doc: textarea.value,
        extensions: [
            basicSetup,
            python(),
            themeCompartment.of(editorTheme(activeTheme())),
            EditorView.updateListener.of((update) => {
                if (update.docChanged) {
                    textarea.value = update.state.doc.toString();
                }
            }),
        ],
        parent: container,
    });

    textarea.hidden = true;

    const activity = textarea.closest(".learn-activity");

    if (activity) {
        const button = activity.querySelector("button");
        const output = activity.querySelector(".learn-output");

        if (button && output) {
            output.textContent = "Ready.";

            button.addEventListener("click", () => {
                runPython(editor, button, output);
            });

            button.disabled = false;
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
