"use strict";

// Live car checks for the project portal. They only read the car:
//   /api/status       platform status (Launchpad, cached about 3 s)
//   /api/live         runtime readings and recent robot commands (read only)
//   /api/calibration  saved calibration
// Every check keeps working, and says so, when the car does not answer.
(function () {
    const POLL_MS = 1000;
    const MANUAL_DRIVE_OWNER = "Launchpad Manual Drive";

    function el(tag, attrs, children) {
        const node = document.createElement(tag);
        Object.entries(attrs || {}).forEach(([key, value]) => {
            if (key === "text") {
                node.textContent = value;
            } else if (key === "html") {
                node.innerHTML = value;
            } else {
                node.setAttribute(key, value);
            }
        });
        (children || []).forEach((child) => node.appendChild(child));
        return node;
    }

    async function getJson(path) {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 8000);
        try {
            const response = await fetch(path, { cache: "no-store", signal: controller.signal });
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }
            return await response.json();
        } finally {
            clearTimeout(timer);
        }
    }

    function poll(fn, interval) {
        let stopped = false;
        async function loop() {
            if (stopped) {
                return;
            }
            if (!document.hidden) {
                await fn().catch(() => {});
            }
            setTimeout(loop, interval);
        }
        loop();
        return () => {
            stopped = true;
        };
    }

    // A row: state is "pass", "fail", "wait" or "off" (car not answering).
    function row(label) {
        const status = el("span", { class: "check-state state-wait", text: "Checking…" });
        const detail = el("span", { class: "check-detail" });
        const item = el("li", { class: "check-row" }, [
            el("span", { class: "check-icon", "aria-hidden": "true" }),
            el("span", { class: "check-label", text: label }),
            status,
            detail,
        ]);
        return {
            item,
            set(state, text, extra) {
                item.className = `check-row is-${state}`;
                status.className = `check-state state-${state}`;
                status.textContent = text;
                detail.textContent = extra || "";
            },
        };
    }

    function frame(section, title, intro) {
        section.innerHTML = "";
        const message = el("p", { class: "check-offline", hidden: "" });
        section.append(
            el("h2", { class: "car-check-title", text: title }),
            el("p", { class: "check-intro", text: intro }),
            message
        );
        return {
            offline(isOffline) {
                message.hidden = !isOffline;
                message.textContent = isOffline
                    ? "Your car is not answering. Check that you are on the car's Wi-Fi and the car is switched on. This check will keep trying."
                    : "";
                section.classList.toggle("is-offline", isOffline);
            },
        };
    }

    function list(section, rows) {
        const ul = el("ul", { class: "check-list" }, rows.map((r) => r.item));
        section.appendChild(ul);
        return ul;
    }

    function value(reading) {
        return reading && reading.ok ? reading.value : null;
    }

    function fmt(number, digits) {
        return typeof number === "number" ? number.toFixed(digits) : "--";
    }

    function markDone(section) {
        section.classList.add("check-passed");
    }

    // 1. Sensors detected after wiring.
    function sensorsCheck(section) {
        const ui = frame(
            section,
            "Live check: are your parts detected?",
            "Switch your car on. Each part turns green when the car detects it."
        );
        const hat = row("Robot HAT (motor and servo controller)");
        const ultrasonic = row("Ultrasonic sensor");
        const grayscale = row("Grayscale module");
        const camera = row("Camera");
        list(section, [hat, ultrasonic, grayscale, camera]);

        poll(async () => {
            let status;
            try {
                status = await getJson("/api/status");
            } catch (error) {
                ui.offline(true);
                [hat, ultrasonic, grayscale, camera].forEach((r) => r.set("off", "No answer"));
                return;
            }
            ui.offline(false);
            const hardware = status.hardware || {};
            const i2c = hardware.i2c || {};
            const sensors = hardware.sensors || {};
            const vision = hardware.vision || {};
            const runtime = status.runtime || {};

            const hatFound = i2c.available && (i2c.devices || []).length > 0 && runtime.hardware_initialized;
            hat.set(
                hatFound ? "pass" : "fail",
                hatFound ? "Detected" : "Not detected",
                hatFound ? `I²C ${(i2c.devices || []).join(", ")}` : i2c.error || "Check the Robot HAT is seated."
            );

            ultrasonic.set(
                sensors.ultrasonic_available ? "pass" : "fail",
                sensors.ultrasonic_available ? "Detected" : "No echo",
                sensors.ultrasonic_available
                    ? `${fmt(sensors.ultrasonic_distance, 1)} cm`
                    : sensors.ultrasonic_error || "Check the trigger and echo wires."
            );

            const grayOk = sensors.grayscale_available && sensors.grayscale_plausible;
            grayscale.set(
                grayOk ? "pass" : "fail",
                grayOk ? "Detected" : "Not reading",
                (sensors.grayscale_values || []).join(", ") || sensors.error || ""
            );

            const camOk = vision.camera_running && vision.camera_has_frame;
            camera.set(
                camOk ? "pass" : "fail",
                camOk ? "Detected" : "No picture",
                camOk ? "Sending frames" : vision.error || "Check the camera ribbon cable."
            );

            if (hatFound && sensors.ultrasonic_available && grayOk && camOk) {
                markDone(section);
            }
        }, 5000);
    }

    // 2. Drive forward, then turn left, plus calibration.
    function driveCheck(section) {
        const ui = frame(
            section,
            "Live check: drive forward, then turn left",
            "Open Manual Drive, drive forward, then steer left. Each step gets a checkmark when your car receives the command."
        );
        const forward = row("Drive forward");
        const left = row("Then turn left");
        const steering = row("Steering calibration");
        const camera = row("Camera centered");
        list(section, [forward, left, steering, camera]);
        const reset = el("button", { type: "button", class: "btn btn-outline-primary btn-sm", text: "Start over" });
        section.appendChild(reset);

        let baseline = null;
        let forwardAt = null;
        let leftAt = null;
        reset.addEventListener("click", () => {
            baseline = null;
            forwardAt = null;
            leftAt = null;
            section.classList.remove("check-passed");
        });

        poll(async () => {
            let live;
            let calibration = null;
            try {
                live = await getJson("/api/live");
                calibration = await getJson("/api/calibration").catch(() => null);
            } catch (error) {
                ui.offline(true);
                [forward, left, steering, camera].forEach((r) => r.set("off", "No answer"));
                return;
            }
            ui.offline(false);
            const activity = value(live.activity);
            if (!activity) {
                forward.set("fail", "Robot service not answering", live.activity && live.activity.error);
                left.set("wait", "Waiting");
            } else {
                if (baseline === null) {
                    baseline = activity.sequence;
                }
                activity.commands
                    .filter((c) => c.sequence > baseline)
                    .forEach((c) => {
                        const p = c.params || {};
                        if (!forwardAt && c.command === "drive_forward" && (p.speed === undefined || p.speed > 0)) {
                            forwardAt = c.sequence;
                        }
                        const isLeft =
                            c.command === "steering_left" ||
                            (c.command === "steering_angle" && typeof p.angle === "number" && p.angle < 0);
                        if (forwardAt && !leftAt && isLeft && c.sequence > forwardAt) {
                            leftAt = c.sequence;
                        }
                    });
                forward.set(forwardAt ? "pass" : "wait", forwardAt ? "Received" : "Waiting for forward");
                left.set(
                    leftAt ? "pass" : "wait",
                    leftAt ? "Received" : forwardAt ? "Waiting for a left turn" : "Drive forward first"
                );
            }

            if (calibration && calibration.calibration) {
                const cal = calibration.calibration;
                const offset = cal.steering ? cal.steering.offset : null;
                steering.set(
                    calibration.saved ? "pass" : "wait",
                    calibration.saved ? "Saved" : "Not saved yet",
                    `Steering offset ${fmt(offset, 1)}°. Use Calibration to center the wheels and save.`
                );
            } else {
                steering.set("fail", "Unavailable");
            }

            const mount = value(live.camera_mount);
            if (mount) {
                const pan = mount.pan_angle ?? mount.pan;
                const tilt = mount.tilt_angle ?? mount.tilt;
                const centered =
                    typeof pan === "number" && typeof tilt === "number" && Math.abs(pan) <= 2 && Math.abs(tilt) <= 2;
                camera.set(
                    centered ? "pass" : "wait",
                    centered ? "Centered" : "Not centered",
                    `Pan ${fmt(pan, 0)}°, tilt ${fmt(tilt, 0)}°`
                );
            } else {
                camera.set("fail", "Unavailable", live.camera_mount && live.camera_mount.error);
            }

            if (forwardAt && leftAt) {
                markDone(section);
            }
        }, POLL_MS);
    }

    // 3. Ultrasonic distance with a 20 cm target.
    function ultrasonicCheck(section) {
        const TARGET = 20;
        const TOLERANCE = 3;
        const NEEDED = 3;
        const ui = frame(
            section,
            "Live check: hold your hand 20 cm away",
            `Hold your hand flat about 20 cm in front of the ultrasonic sensor. The check passes after ${NEEDED} readings in a row between ${TARGET - TOLERANCE} and ${TARGET + TOLERANCE} cm.`
        );
        const readout = el("div", { class: "check-readout", text: "-- cm" });
        section.appendChild(readout);
        const target = row(`Hand at ${TARGET} cm`);
        list(section, [target]);
        let streak = 0;
        let passed = false;

        poll(async () => {
            let live;
            try {
                live = await getJson("/api/live?ultrasonic=1");
            } catch (error) {
                ui.offline(true);
                target.set("off", "No answer");
                return;
            }
            ui.offline(false);
            const distance = value(live.ultrasonic);
            if (typeof distance !== "number") {
                readout.textContent = "No echo";
                streak = 0;
                if (!passed) {
                    target.set("fail", "No reading", live.ultrasonic && live.ultrasonic.error);
                }
                return;
            }
            readout.textContent = `${distance.toFixed(1)} cm`;
            streak = Math.abs(distance - TARGET) <= TOLERANCE ? streak + 1 : 0;
            if (streak >= NEEDED) {
                passed = true;
            }
            if (passed) {
                target.set("pass", "Passed", `Last reading ${distance.toFixed(1)} cm`);
                markDone(section);
            } else {
                target.set(
                    "wait",
                    streak ? `Hold still (${streak}/${NEEDED})` : distance < TARGET ? "Move back" : "Move closer",
                    `${distance.toFixed(1)} cm`
                );
            }
        }, POLL_MS);
    }

    // 4. Grayscale readings on and off the line.
    function grayscaleCheck(section) {
        const ui = frame(
            section,
            "Live check: on the line and off the line",
            "Watch the three readings change. A dark line reflects less light, so a sensor over the line reads lower than one over the light floor."
        );
        const names = ["Left", "Middle", "Right"];
        const cells = names.map(() => el("strong", { text: "--" }));
        section.appendChild(
            el(
                "div",
                { class: "check-gray" },
                names.map((name, i) => el("div", { class: "check-gray-cell" }, [el("span", { text: name }), cells[i]]))
            )
        );
        const off = row("1. All three sensors over the light floor");
        const on = row("2. Middle sensor over the dark line");
        list(section, [off, on]);
        const buttons = el("div", { class: "car-buttons" });
        const offButton = el("button", { type: "button", class: "btn btn-outline-primary", text: "Record off the line" });
        const onButton = el("button", { type: "button", class: "btn btn-outline-primary", text: "Record on the line" });
        buttons.append(offButton, onButton);
        section.appendChild(buttons);

        let latest = null;
        let offValues = null;
        off.set("wait", "Place the car, then record");
        on.set("wait", "Record off the line first");

        offButton.addEventListener("click", () => {
            if (!latest) {
                return;
            }
            offValues = latest.slice();
            off.set("pass", "Recorded", offValues.join(", "));
            on.set("wait", "Move the middle sensor over the line, then record");
        });
        onButton.addEventListener("click", () => {
            if (!latest || !offValues) {
                return;
            }
            const onValues = latest.slice();
            const drop = offValues[1] - onValues[1];
            const enough = drop >= Math.max(50, offValues[1] * 0.25);
            on.set(
                enough ? "pass" : "fail",
                enough ? "The middle reading dropped" : "No clear change",
                `${onValues.join(", ")} (middle changed by ${drop})`
            );
            if (enough) {
                markDone(section);
            }
        });

        poll(async () => {
            let live;
            try {
                live = await getJson("/api/live");
            } catch (error) {
                ui.offline(true);
                latest = null;
                cells.forEach((c) => {
                    c.textContent = "--";
                });
                return;
            }
            ui.offline(false);
            const values = value(live.grayscale);
            latest = Array.isArray(values) ? values : null;
            cells.forEach((cell, i) => {
                cell.textContent = latest ? String(latest[i]) : "--";
            });
        }, POLL_MS);
    }

    // 5. Test my code: watch a notebook drive the car.
    function testCodeCheck(section) {
        const lineFollowing = section.dataset.stepSlug === "grayscale-module-activity";
        const ui = frame(
            section,
            "Test my code",
            "Run your notebook. While your code controls the car, this panel logs every motor and steering command and the sensor readings."
        );
        const control = row("Your code is controlling the car");
        list(section, [control]);
        const summary = el("p", { class: "check-summary" });
        const table = el("table", { class: "table table-sm check-log" });
        table.innerHTML =
            "<thead><tr><th>Time</th><th>Event</th><th>Details</th></tr></thead><tbody></tbody>";
        const clear = el("button", { type: "button", class: "btn btn-outline-primary btn-sm", text: "Clear log" });
        section.append(summary, table, clear);
        const body = table.querySelector("tbody");

        let lastSequence = null;
        let run = null;
        let lastSensorLog = 0;

        clear.addEventListener("click", () => {
            body.innerHTML = "";
            summary.textContent = "";
        });

        function log(time, event, details) {
            const stamp = new Date(time * 1000).toLocaleTimeString();
            body.prepend(el("tr", {}, [el("td", { text: stamp }), el("td", { text: event }), el("td", { text: details })]));
            while (body.children.length > 200) {
                body.lastChild.remove();
            }
        }

        poll(async () => {
            let live;
            try {
                live = await getJson(lineFollowing ? "/api/live" : "/api/live?ultrasonic=1");
            } catch (error) {
                ui.offline(true);
                control.set("off", "No answer");
                return;
            }
            ui.offline(false);
            const activity = value(live.activity);
            if (!activity) {
                control.set("fail", "Robot service not answering", live.activity && live.activity.error);
                return;
            }
            if (lastSequence === null) {
                lastSequence = activity.sequence;
            }
            activity.commands
                .filter((c) => c.sequence > lastSequence)
                .forEach((c) => {
                    const params = Object.entries(c.params || {})
                        .map(([k, v]) => `${k}=${typeof v === "number" ? Math.round(v * 100) / 100 : v}`)
                        .join(" ");
                    log(c.time, c.command.replace(/_/g, " "), `${params} (${c.owner || "unknown"})`);
                    if (run && c.command !== "acquire_control" && c.command !== "release_control") {
                        run.commands += 1;
                    }
                });
            lastSequence = activity.sequence;

            const owner = activity.control_owner;
            const student = owner && owner !== MANUAL_DRIVE_OWNER;
            if (student) {
                if (!run) {
                    run = { owner, start: live.time, commands: 0 };
                    summary.textContent = "";
                }
                control.set("pass", "Running", owner);
                if (live.time - lastSensorLog >= 1) {
                    lastSensorLog = live.time;
                    const gray = value(live.grayscale);
                    const distance = value(live.ultrasonic);
                    const reading = lineFollowing
                        ? `grayscale ${Array.isArray(gray) ? gray.join(", ") : "--"}`
                        : `distance ${typeof distance === "number" ? distance.toFixed(1) + " cm" : "no echo"}`;
                    log(live.time, "sensor", reading);
                }
            } else {
                if (run) {
                    const seconds = Math.max(0, live.time - run.start).toFixed(0);
                    summary.textContent = `Last run: ${run.owner} controlled the car for ${seconds} s and sent ${run.commands} commands.`;
                    markDone(section);
                    run = null;
                }
                control.set(
                    "wait",
                    owner === MANUAL_DRIVE_OWNER ? "Manual Drive has control" : "Waiting for your code",
                    "Run the cells that create BetaboxCar and drive."
                );
            }
        }, POLL_MS);
    }

    // 6. Battery and connection before starting.
    function connectionCheck(section) {
        const ui = frame(
            section,
            "Live check: battery and connection",
            "Before you start, make sure your laptop is talking to your car and the battery is charged."
        );
        const link = row("Connected to your car");
        const robot = row("Robot service ready");
        const battery = row("Battery");
        const jupyter = row("JupyterHub ready");
        list(section, [link, robot, battery, jupyter]);

        poll(async () => {
            let status;
            try {
                status = await getJson("/api/status");
            } catch (error) {
                ui.offline(true);
                link.set("off", "No answer", "Join the car's Wi-Fi network, then wait a few seconds.");
                [robot, battery, jupyter].forEach((r) => r.set("off", "Unknown"));
                return;
            }
            ui.offline(false);
            link.set("pass", "Connected", `${status.hostname || "car"} (${(status.ip_addresses || [])[0] || ""})`);
            const runtime = status.runtime || {};
            robot.set(runtime.ready ? "pass" : "fail", runtime.ready ? "Ready" : "Not ready", status.runtime_error || "");
            const bat = (status.hardware || {}).battery || {};
            const state = bat.state || "unknown";
            const good = bat.available && (state === "ok" || state === "normal");
            battery.set(
                good ? "pass" : state === "low" ? "wait" : "fail",
                good ? "Charged" : state === "low" ? "Low, charge soon" : "Charge the battery",
                `${fmt(bat.voltage, 2)} V`
            );
            jupyter.set(
                status.jupyterhub_proxy_available ? "pass" : "fail",
                status.jupyterhub_proxy_available ? "Ready" : "Not ready"
            );
            if (good && runtime.ready && status.jupyterhub_proxy_available) {
                markDone(section);
            }
        }, 5000);
    }

    const CHECKS = {
        sensors: sensorsCheck,
        drive: driveCheck,
        ultrasonic: ultrasonicCheck,
        grayscale: grayscaleCheck,
        "test-code": testCodeCheck,
        connection: connectionCheck,
    };

    document.querySelectorAll(".car-check[data-check]").forEach((section) => {
        const check = CHECKS[section.dataset.check];
        if (check) {
            check(section);
        }
    });
})();
