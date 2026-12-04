"use strict";

// Car portal behavior: progress in localStorage, sidebar toggle, car status,
// and a message when a video is not stored on this car.
(function () {
    const KEY = "betabox-portal:sdc:v1";

    function load() {
        try {
            return JSON.parse(localStorage.getItem(KEY)) || { done: {}, last: null };
        } catch (error) {
            return { done: {}, last: null };
        }
    }

    function save(state) {
        try {
            localStorage.setItem(KEY, JSON.stringify(state));
        } catch (error) {
            // Private browsing can block storage; the portal still works.
        }
    }

    const state = load();

    function paintChecks() {
        document.querySelectorAll("[data-step]").forEach((element) => {
            if (element.tagName === "ARTICLE") {
                return;
            }
            element.classList.toggle("is-done", Boolean(state.done[element.dataset.step]));
        });

        document.querySelectorAll("[data-complete]").forEach((button) => {
            const done = Boolean(state.done[button.dataset.complete]);
            button.classList.toggle("is-done", done);
            button.textContent = done ? "Completed ✓ (click to undo)" : "Mark this step complete";
        });

        document.querySelectorAll(".section-progress").forEach((element) => {
            const items = Array.from(
                document.querySelectorAll(`[data-section="${element.dataset.section}"]`)
            );
            const list = sectionSteps(element.dataset.section);
            if (!list.length) {
                return;
            }
            const done = list.filter((slug) => state.done[slug]).length;
            const percent = Math.round((done / list.length) * 100);
            element.innerHTML =
                `${done} of ${list.length} steps complete` +
                `<span class="bar"><span style="width:${percent}%"></span></span>`;
            void items;
        });
    }

    function sectionSteps(section) {
        const holder = document.querySelector("[data-sections]");
        if (holder) {
            try {
                return JSON.parse(holder.dataset.sections)[section] || [];
            } catch (error) {
                return [];
            }
        }
        return Array.from(document.querySelectorAll("li[data-step]")).map(
            (item) => item.dataset.step
        );
    }

    document.addEventListener("click", (event) => {
        const complete = event.target.closest("[data-complete]");
        if (complete) {
            const slug = complete.dataset.complete;
            if (state.done[slug]) {
                delete state.done[slug];
            } else {
                state.done[slug] = Date.now();
            }
            save(state);
            paintChecks();
            return;
        }

        const next = event.target.closest("[data-next]");
        const article = document.querySelector("article[data-step]");
        if (next && article && !state.done[article.dataset.step]) {
            state.done[article.dataset.step] = Date.now();
            save(state);
        }

        if (event.target.closest("[data-reset-progress]")) {
            if (window.confirm("Reset your progress for this project in this browser?")) {
                state.done = {};
                state.last = null;
                save(state);
                paintChecks();
            }
        }
    });

    const article = document.querySelector("article[data-step]");
    if (article) {
        state.last = location.pathname.split("/").pop();
        save(state);
    }

    const resume = document.querySelector(".portal-continue");
    if (resume && state.last) {
        resume.hidden = false;
        resume.querySelector("a").href = state.last;
    }

    // Sidebar collapse, same behavior and storage key as projects.betabox.com.
    function setCollapsed(collapsed) {
        document
            .querySelectorAll(".sidenav-header, .list-item")
            .forEach((element) => element.classList.toggle("collapsed", collapsed));
        document
            .querySelectorAll(".custom-sticky-wrapper")
            .forEach((element) => element.classList.toggle("expended", collapsed));
    }

    document.querySelectorAll(".toggler").forEach((toggler) => {
        toggler.addEventListener("click", () => {
            const collapsed = !document.querySelector(".sidenav-header").classList.contains("collapsed");
            setCollapsed(collapsed);
            localStorage.setItem("sidebarCollapsed", collapsed ? "true" : "false");
        });
    });
    if (localStorage.getItem("sidebarCollapsed") === "true") {
        setCollapsed(true);
    }

    // Videos that were too large to copy onto the car show a short note.
    document.querySelectorAll(".portal-video video").forEach((video) => {
        video.addEventListener("error", () => {
            const note = document.createElement("div");
            note.className = "video-missing";
            note.textContent =
                "This video is not stored on this car. Watch it on projects.betabox.com when you are back on school Wi-Fi.";
            video.replaceWith(note);
        });
    });

    // The banner turns red when Launchpad stops answering.
    function checkCar() {
        fetch("/api/health", { cache: "no-store" })
            .then((response) => response.ok)
            .catch(() => false)
            .then((ok) => {
                document.querySelectorAll(".car-banner").forEach((banner) => {
                    banner.classList.toggle("car-offline", !ok);
                    banner.querySelector("strong").textContent = ok
                        ? "You're connected to your car."
                        : "Your car is not responding. Check that you are on the car's Wi-Fi.";
                });
            });
    }
    checkCar();
    window.setInterval(checkCar, 15000);

    paintChecks();
})();
