<a id="readme-top"></a>

# Raspberry Pi Epaper Photo Frame

This project displays photos on an Epaper photo frame using a connected Raspberry Pi Zero.
This repo holds both the onboard software for the Pi and the scripts to convert photos on a
computer and send them to the Pi over the network.

Photos are converted on a computer and only finished bitmaps are sent to a frame.

## Table of Contents

- [Getting Started](#getting-started)
  - [Cloning](#cloning)
  - [File Structure](#file-structure)
  - [Setting up the Raspberry Pi](#setting-up-the-raspberry-pi)
  - [Connecting to the Pi](#connecting-to-the-pi)
  - [Installing the onboard software](#installing-the-onboard-software)
  - [Adding a wifi network to a running frame](#adding-a-wifi-network-to-a-running-frame)
  - [Loading photos](#loading-photos)
- [Adding a frame](#adding-a-frame)
- [Deploying code changes](#deploying-code-changes)
- [Development](#development)
- [Authors](#authors)

## Getting Started

### Cloning

```bash
git clone https://github.com/decmccoy/epaper-rolling-photo-display.git
```

### File Structure

#### Onboard Pi files

```text
├── ~/
│   ├── epaper/                         # this repo, cloned onto the Pi
│   │   ├── pi/
│   │   │   ├── main_loop.py            # the display loop, started by systemd
│   │   │   ├── display.py              # Waveshare panel wrapper
│   │   │   └── config.py               # settings, all overridable by environment variable
│   │   ├── deploy/
│   │   │   ├── install.sh              # one-time setup on a fresh image
│   │   │   ├── epaper.service          # runs the display loop
│   │   │   ├── epaper-update.*         # timer that pulls updates from GitHub
│   │   │   ├── pull-deploy.sh          # pulls from GitHub and restarts the frame
│   │   │   ├── render-units.sh         # fills this frame's user and path into the units
│   │   │   ├── epaper.env.example      # template for /etc/epaper/epaper.env
│   │   │   └── add-wifi.sh             # adds a wifi network to a running frame
│   │   └── requirements-pi.txt
│   └── epaper-data/                    # photos and display state
├── /etc/epaper/
│   └── epaper.env                      # this frame's settings, from epaper.env.example
└── /etc/systemd/system/
    ├── epaper.service                  # rendered from deploy/epaper.service
    └── epaper-update.*                 # rendered from deploy/epaper-update.*
```

> The `.service` files in `deploy/` are templates. They have
> `__EPAPER_USER__` and `__EPAPER_REPO__` placeholders that `render-units.sh` fills in with
> the real values before installing them to `/etc/systemd/system`.
>
> `epaper.env` lives outside the git working tree so that the `git reset --hard` doesn't delete it.

#### Image transfer script files

```text
├── sender/
│   ├── prepare.py          # step 1: unzip and convert an album
│   ├── send.py             # step 2: send the result to the frames
│   ├── common.py           # settings
│   ├── conversion.py       # HEIC/JPG/PNG -> 7-colour bitmap
│   └── transfer.py         # SFTP mirror to a frame
├── prepared/       # output of step 1, input of step 2
├── frames.json     # one entry per frame
└── requirements-sender.txt
```

### Setting up the Raspberry Pi

#### Dependencies

- [Raspberry Pi Imager](https://www.raspberrypi.com/software/)
- An SSH client ([PuTTY](https://www.chiark.greenend.org.uk/~sgtatham/putty/latest.html) on
  Windows, or the built-in `ssh` command)
- [Bonjour Print Services](https://support.apple.com/kb/DL999), if you are on Windows and want
  to reach the Pi by its `.local` name

#### Imaging the micro SD card

- Plug the card into a computer, open the imager and select **Raspberry Pi OS Lite (32-bit)**, under `Raspberry Pi OS (other)`

    > ⚠️ The Pi Zero W is ARMv6 and the 64-bit images will not boot. Lite rather than Desktop, because there is no monitor and only 512&nbsp;MB of RAM.

- Set the hostname, and the username and password
    > ⚠️ Don't forget these values
- Enter the wifi credentials
- Set the locale and timezone
- Enable SSH

    > Public-key authentication is recommended over a password. Generate a key first if you don't already have one, then paste the public half into the imager:
    >
    > ```bash
    > ssh-keygen -t ed25519 -C "epaper-frame"
    > ```

- Write this image to the card

#### Enabling USB gadget mode

Before ejecting the card, while the `bootfs` partition is still visible, enable USB gadget
mode. This gives you a shell over a plain USB cable even when the wifi settings are wrong,
which saves re-imaging the card.

- In `config.txt`, under `[all]`, add `dtoverlay=dwc2`
- In `cmdline.txt` insert `modules-load=dwc2,g_ether` immediately after `rootwait`
    > ⚠️ Ensure `cmdline.txt` stays one single line

#### First boot

Insert the micro SD into the Pi and plug it in. The first boot can take up to ten minutes.

### Connecting to the Pi

#### Over a USB cable

Connect a cable from your computer to the Pi's `USB` port (*not** `PWR IN`). With gadget mode enabled the Pi will appear as a network device:

```bash
ssh <username>@<hostname>.local
```

> On Windows, this requires Bonjour, so install it if the hostname is not found.

#### Over wifi

Once the Pi has joined your network you can reach it over wifi with the same command:

```bash
ssh <username>@<hostname>.local
```

### Installing the onboard software

Once connected to the Pi:

```bash
sudo apt update && sudo apt install -y git
git clone https://github.com/decmccoy/epaper-rolling-photo-display.git ~/epaper
~/epaper/deploy/install.sh
```

> The Lite image does not ship `git`, so it has to be installed before the clone.

`install.sh` enables SPI, installs the apt packages, creates the virtualenv, fetches the
Waveshare driver, writes this frame's settings file, and renders and enables both systemd
units for the current user. It is safe to re-run.

Review this frame's settings and restart to pick them up:

```bash
sudo nano /etc/epaper/epaper.env
sudo systemctl restart epaper
```

> A re-run of `install.sh` never overwrites an existing `/etc/epaper/epaper.env`

Check that the system is running:

```bash
systemctl status epaper
```

To turn on the debug pi logging:

```bash
sudo systemctl stop epaper
set -a; . /etc/epaper/epaper.env; set +a
EPAPER_DEBUG=1 ~/epaper/.venv/bin/python -m pi.main_loop
```

> Only systemd reads `/etc/epaper/epaper.env`, so a run started by hand would otherwise use
> the built-in defaults rather than this frame's settings — including a different photo
> folder. Sourcing it first is what makes the debug run match what the service does.
> `EPAPER_DEBUG=1` on the command line still wins over anything in the file.

### Adding a wifi network to a running frame

- Connect over usb cable or a network that it is already connected to
- Run:

```bash
~/epaper/deploy/add-wifi.sh "<SSID>"
```

It prompts for the password rather than taking it as an argument, so the password never
lands in `~/.bash_history` or in the process list. Set `WIFI_HIDDEN=1` for a network that
does not broadcast its SSID, or `WIFI_PRIORITY=<n>` to change which network wins when both
are in range (higher wins; the default is 10).

> The Zero W radio is 2.4&nbsp;GHz only, so the network has to broadcast a 2.4&nbsp;GHz band.

### Loading photos

Install the desktop dependencies:

```bash
pip install -r requirements-sender.txt
```

- If necessary, create and fill out `frames.json` (see [EXAMPLE_frames.json](EXAMPLE_frames.json))
- Download all the photos as a zip file
- In the base directory, convert the photos:

```bash
python -m sender.prepare --zip "path/to/album.zip"
```

> The results will be in `prepared/bitmap/`.

- Send:

```bash
python -m sender.send --target parents
```

`frames.json` names each frame, and those names are what `--target` matches:

```json
{
  "targets": {
    "living-room": {
      "host_name": "frame-lounge.local",
      "username": "darcy",
      "key_filename": "~/.ssh/id_ed25519",
      "remote_photos_path": "/home/darcy/epaper-data/photos"
    },
    "parents": {
      "host_name": "frame-parents.local",
      "username": "mom_dad",
      "key_filename": "~/.ssh/id_ed25519",
      "remote_photos_path": "/home/mom_dad/epaper-data/photos"
    }
  }
}
```

`remote_photos_path` is that frame's `EPAPER_DATA` plus `/photos`.

`sender.prepare` flags:

| Flag | Effect |
| --- | --- |
| `--zip` | The exported album zip. Required. |
| `--album` | Subfolder inside the zip. Omit to use everything. |
| `--compare` | Also write a sheet per photo to `prepared/compare/`, comparing the old and new conversions. |
| `--verbose` | Log every file, not just a summary per photo. |

`sender.send` flags:

| Flag | Effect |
| --- | --- |
| `--target` | Frame to send to, by name. Repeatable. Omit to send to all of them. |
| `--force` | Re-upload every photo, not just the ones the frame is missing. |
| `--config` | Point at a different settings file. |
| `--verbose` | Log extra detail. |

> Each frame is reported separately and the command exits non-zero if any of them failed.
> It refuses to send if the last `sender.prepare` did not finish, because photos missing from
> `prepared/` are deleted from the frame.

Photos are matched by filename. A bitmap whose name the frame already has is left as is,
and a name the album no longer contains is deleted from the frame.

> The one thing this cannot see is a photo whose **content** changed while its **name** stayed
> the same. That is rare for photos, but it is guaranteed after any edit to `conversion.py`. Convert the photos again, then send with `--force` to send all the photos:
>
> ```bash
> python -m sender.prepare --zip "path/to/album.zip"
> python -m sender.send --force --target parents
> ```

## Adding a frame

- Follow the steps above except with its own hostname, username and wifi. You can use the same public key
- Add another entry to `frames.json`, with the hostname, username and `remote_photos_path`

## Deploying code changes

Each frame checks GitHub `main` every hour and restarts itself if anything changed. Overide the branch by setting `EPAPER_BRANCH` in the pi `.env` file. Example: `EPAPER_BRANCH=my-branch`

To force an immediate update, or to check on it:

```bash
sudo systemctl start epaper-update.service
journalctl -u epaper-update -n 20
```

The hourly deploy updates code only. A change to the systemd units is not picked up. After changing a
unit, install it by hand on each frame:

```bash
~/epaper/deploy/render-units.sh
sudo systemctl restart epaper
```

## Development

The display loop can run on a normal computer without a panel attached:

```bash
EPAPER_DRY_RUN=1 EPAPER_DISPLAY_SECONDS=2 python -m pi.main_loop
```

Every setting in `pi/config.py` has an environment variable override, listed in that file.
On a real frame the ones that vary per device are set in `/etc/epaper/epaper.env`; the rest
keep their defaults. Photos and display state live in `~/epaper-data`, deliberately outside
the git working tree so that a deploy's `git reset --hard` can never delete them.

## Authors

- [decmccoy](https://github.com/decmccoy)
- [darcymccoy](https://github.com/darcymccoy)

<p align="right">(<a href="#readme-top">back to top</a>)</p>
