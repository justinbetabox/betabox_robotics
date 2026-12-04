# Car project portal

Students read the Self-Driving Car project on projects.betabox.com over school
Wi-Fi, then switch to the car's Wi-Fi to code and drive. The portal removes that
switch. Each car serves an offline copy of the project at `http://<robot>/project/`,
next to Launchpad and JupyterHub, so students can follow every step while they are
connected only to the car.

## What it is

* A static site exported from projects.betabox.com (WordPress, theme "beatbox").
  It uses the same sections, steps, theme CSS and layout as the live project:
  1. Building A Self Driving Car (12 steps)
  2. Self Driving Car Lessons and Activities (15 steps)
  3. Self Driving Car: Discover Titan Activities (2 steps)
* All images, theme CSS, logos and fonts are copied locally. The page makes no
  network calls. The only external links are two download links in "Writing the
  Image File", which are marked "(needs internet)".
* Project videos are local mp4 files played with the browser's video player.
* A banner on every page says "You're connected to your car." It checks
  `/api/health` every 15 seconds and turns red if Launchpad stops answering.
* Progress is kept in the browser's localStorage (key `betabox-portal:sdc:v1`).
  Students mark steps complete, or a step is marked when they press Next Step.
* Steps that use the car get an "On your car" panel with buttons that open, in a
  new tab, the matching JupyterHub notebook, Manual Drive, Vision or Calibration.
  The mapping is in `car_links.json`. Notebook buttons use
  `/hub/user-redirect/lab/tree/curriculum/<unit>/<lesson>.ipynb`, so JupyterHub
  asks students to sign in first if they have not.
* `notebooks.html` lists all 19 Unit 1 and Unit 2 notebooks with open buttons.

## How it is served

* `deployment/nginx/betabox.conf` serves `/opt/betabox/portal/` at `/project/`
  as static files. Nginx handles the video range requests.
* `launchpad/routes/project.py` adds the `project-page` route that the new
  Launchpad "Project" card and the "Project" link in every interior page header
  use. It redirects to `/project/`, and serves the portal itself when Launchpad
  is opened directly on port 8088.
* `betabox-project.desktop` opens `http://localhost/project/` from a Pi desktop
  (installed to `/usr/share/applications`, the service user's Desktop and
  `/etc/skel/Desktop`). Pi OS Lite has no desktop, so on a classroom car the
  Launchpad card is the main way in.

## Installing and updating content

`deployment/install.sh` calls `deployment/portal/install.sh` before it configures
Nginx. That script exports the portal from projects.betabox.com into
`/opt/betabox/portal`, downloads the videos, and installs the shortcut. A failed
export only prints a warning, so the platform install still finishes.

To refresh the content on a car that has internet:

```bash
cd /opt/libs/betabox_robotics
deployment/portal/install.sh                      # re-export text, images and videos
BETABOX_PORTAL_VIDEOS=skip deployment/portal/install.sh   # text and images only
```

To build a portal once and copy it onto many cars or into an image:

```bash
python3 deployment/portal/export_portal.py --videos transcode   # writes deployment/portal/site/
BETABOX_PORTAL_BUNDLE=deployment/portal/site deployment/portal/install.sh
```

`--videos transcode` re-encodes the 1080p and 4K source videos to 720p H.264
(about 0.5 GB in place of 1.7 GB). It needs ffmpeg and is slow on a Pi, so run it
on a laptop. `--video-source DIR` reuses already-encoded files with the original
names. `site/` is build output and is not committed.

When the steps on projects.betabox.com change, rerun the export. When a step
should point at a different notebook or tool, edit `car_links.json`.
`site/manifest.json` records the export time and each step's WordPress
`modified` date, so you can see how old a car's copy is.

## Known gaps

* The live project text still describes the older PiCar-X setup (`picarx`,
  `lessons/3.basic_movement`, `10.42.0.1:8000`). The "On your car" panels point
  at the matching notebooks in `curriculum/`, but the step text itself should be
  updated on projects.betabox.com.
* Unit 1 Lessons 2, 3, 6 and 7 and Unit 2 Lessons 10 and 11 have no matching
  step on projects.betabox.com. They are listed on the notebooks page.
* Headings use Montserrat (SIL OFL) in place of Gotham, which is a licensed font.
* Students read Section 1 (building the car) before the car can boot, so on the
  car those steps are mainly for reference and repairs.

## Live car checks

Seven steps carry a live check (`static/portal-checks.js`, configured by the
`check` key in `car_links.json`). They only read the car, poll about once a
second while the tab is visible, and show "Your car is not answering" and keep
retrying when a request fails.

| Step | Check | Reads |
|---|---|---|
| Accessing the Platform | connection, robot service, battery, JupyterHub | `/api/status` |
| Wiring the Remaining Sensors | Robot HAT, ultrasonic, grayscale, camera turn green | `/api/status` |
| Manually Controlling Your Car | "drive forward" then "turn left" checkmarks, saved steering calibration, camera centered | `/api/live`, `/api/calibration` |
| Ultrasonic Sensor Lesson | live distance; passes after 3 readings at 20 ± 3 cm | `/api/live?ultrasonic=1` |
| Grayscale Module Lesson | live left/middle/right; record off the line, then on the line; passes when the middle value drops by 25 % (at least 50) | `/api/live` |
| Obstacle Avoidance Activity, Grayscale Module Activity (line following) | "Test my code": shows when a notebook holds the control lease and logs every motor/steering command plus a sensor reading each second | `/api/live` |

Two read-only additions support them:

* The runtime server (`runtime/server.py`) keeps the last 100 successful
  control and actuator commands (command, params without the token, owner,
  time) and answers a new `activity` request (`RobotRuntimeClient.activity()`).
* Launchpad `GET /api/live` (`launchpad/routes/live.py`) returns activity,
  battery, grayscale, drive and camera mount status, and, with `?ultrasonic=1`,
  a 3-sample distance. Each reading reports its own error.
