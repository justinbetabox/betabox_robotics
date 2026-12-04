const shell = document.getElementById("learn-lesson-shell");

const toggle = document.getElementById("learn-sidebar-toggle");

const main = document.getElementById("main-content");

const header = document.querySelector(".interior-header");

const compactLayout = window.matchMedia(
    "(max-width: 800px), (max-height: 500px)",
);

/* Header measurements */

function updateHeaderHeight() {
    if (!header || !main) {
        return;
    }

    const height = header.getBoundingClientRect().height;

    main.style.setProperty("--learn-header-height", `${height}px`);
}

/* Sidebar state */

function setSidebarCollapsed(collapsed) {
    if (!shell || !toggle) {
        return;
    }

    shell.dataset.sidebarCollapsed = String(collapsed);

    toggle.setAttribute("aria-expanded", String(!collapsed));

    const label = collapsed
        ? "Expand lesson navigation"
        : "Collapse lesson navigation";

    toggle.setAttribute("aria-label", label);
    toggle.setAttribute("title", label);

    const icon = toggle.querySelector("span");

    if (icon) {
        icon.textContent = collapsed ? "›" : "‹";
    }
}

function toggleSidebar() {
    const collapsed = shell.dataset.sidebarCollapsed === "true";

    setSidebarCollapsed(!collapsed);
}

/* Initialization */

function initializeLessonLayout() {
    if (!shell || !toggle || !main || !header) {
        return;
    }

    updateHeaderHeight();

    setSidebarCollapsed(compactLayout.matches);

    toggle.addEventListener("click", toggleSidebar);

    window.addEventListener("resize", updateHeaderHeight);

    if ("ResizeObserver" in window) {
        const observer = new ResizeObserver(updateHeaderHeight);

        observer.observe(header);
    }
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initializeLessonLayout, {
        once: true,
    });
} else {
    initializeLessonLayout();
}
