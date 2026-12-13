# Kiosk and tablets

An old tablet, phone or a Raspberry Pi with a screen makes a good frame. This page covers keeping the screen on and hiding the browser bars.

## What smplFrm does on its own

- **Keeps the screen on.** The frame asks the browser for a screen wake lock when it loads, again on your first tap, and again each time you come back to the tab.
- **Falls back to a hidden video.** Where the browser cannot give a wake lock (a plain `http://` address on your network, or an older iPad), the frame plays a tiny silent video you cannot see. Most browsers keep the screen on while a video plays. Some only start it after one tap, so tap the frame once after it loads. Safari keeps the screen on only for a video with sound that does not loop, so the video has a silent sound track, starts over by hand, and turns its sound on at your first tap. See [iPad](#ipad). The sound is turned on in every browser that uses the video, not only Safari, but it was tested on a device only on an iPad. On an Android or Fire tablet it may show a media notification or pause music playing on that tablet.
- **Reports what each screen is doing.** The frame tells the server whether it holds a wake lock, whether the video plays, and whether it is fullscreen. The server writes one line to its log each time that changes for a screen. See [Why did my screen go dark?](#why-did-my-screen-go-dark).
- **Fullscreen button.** A small expand icon sits under the logo in Classic and above the logo in Gallery. Tap it, or press Tab to reach it and then Enter, to hide the browser bars. Tap it again, or press Esc, to leave fullscreen. The button is not shown in browsers that cannot go fullscreen, such as Safari on iPhone.
- **Add to Home Screen.** Adding the frame to the home screen (Chrome menu → Add to Home screen, or Safari Share → Add to Home Screen) opens it fullscreen, with no browser bars.

## iPad

1. Open the frame in Safari at the address set in `SMPL_FRM_HOST`, for example `http://<server-ip>:8321`.
2. Tap the fullscreen button once. This also starts the hidden keep-awake video with its sound on. The sound track is silent, so you hear nothing.
3. Turn off Settings → General → Picture in Picture → Start PiP Automatically. Otherwise, when you leave Safari, the video shows in Picture in Picture for a second or two before smplFrm closes it.
4. Tap the frame once after you come back to Safari. The video's sound needs a tap to start again.

Other options:

- **HTTPS:** served over `https://`, Safari should give a real wake lock, and the video is not needed. Not tested on the iPad. See [Why HTTPS helps](#why-https-helps).
- **A dedicated frame:** set Settings → Display & Brightness → Auto-Lock → Never, and lock the iPad to Safari with Guided Access (see [Kiosk browsers](#kiosk-browsers)).

The video plays with sound on, though it is silent. It may pause music playing on the iPad itself, and may show under Now Playing in Control Center.

Tested on an iPad Air (3rd generation), iPadOS 26.7.3, Safari, over plain `http://`:

| Version | Result |
|---------|--------|
| Silent track, muted, looping | Slept |
| Unmuted, starts over by hand | Stayed awake, after two taps |
| One tap, closes Picture in Picture | One tap on the fullscreen button kept it awake. Picture in Picture showed for a second or two after Home, then closed |

## Why HTTPS helps

Browsers only give a wake lock to a secure page: `https://`, or `http://localhost` on the device itself. Most frames open smplFrm as `http://<server-ip>:8321`, which is not secure, so they use the video fallback. The fallback works in most browsers, but the wake lock is more reliable and uses less power.

To get the wake lock on a network address, use one of these:

- Put smplFrm behind a reverse proxy that serves HTTPS, such as Caddy or Nginx with a certificate.
- On a Raspberry Pi that runs smplFrm itself, open `http://localhost:8321`.
- In Chrome on Android, open `chrome://flags/#unsafely-treat-insecure-origin-as-secure`, add `http://<server-ip>:8321`, and restart Chrome. This tells Chrome to treat that one address as secure.

## Why did my screen go dark?

Look at the server log. With Docker Compose:

```bash
docker compose logs smpl_frm | grep X-Smplfrm-Display
```

Each line names one screen by its address and browser, then its state:

```text
... [INFO] smplfrm.middleware.display_status: X-Smplfrm-Display ip=192.168.1.20 ua='Mozilla/5.0 (Macintosh; ...)' secure_context=0;wake_lock_api=0;lock=none;video=playing;video_time=advancing;video_muted=0;video_loop=manual;video_visible=1;video_pip=0;fullscreen=1;standalone=browser;visibility=visible;gesture_age=42
```

A line is written only when something changes. The frame sends its state only when it asks the server for photos: for the next page of photos and, with Display date on, for each photo's date. With Display date off, lines can be minutes apart, so the last line before the screen went dark can be minutes old. Each screen writes at most one line every 2 seconds, and all screens together at most 30 lines a minute.

| Field | Means |
|-------|-------|
| `secure_context` | `1` on `https://` or `localhost`. The wake lock needs it. |
| `wake_lock_api` | `1` when the browser offers the wake lock API. `lock` says whether it gave one. |
| `lock` | `held`, `none`, or `refused:<reason>`. |
| `video` | `none` (not needed), `playing`, `paused`, `blocked:<reason>` (tap the frame once), or `error:<code>` (`0` when the browser gave no code). |
| `video_time` | `advancing` when the video's time moved in the last 2 seconds, `stalled` when it did not, `none` without a video. |
| `video_muted` | `1` while the video is muted. Safari needs `0`: tap the frame once. |
| `video_loop` | `manual` when the video starts over by hand. `attr` means an old version that loops, which Safari ignores. |
| `video_visible` | `1` when the video is laid out on the page and fills enough of the screen. It is see-through on purpose. |
| `video_pip` | How many times the frame closed Picture in Picture for its video. |
| `fullscreen` | `1` in fullscreen. |
| `standalone` | `browser`, or how a home-screen install opened (`fullscreen`, `standalone`). |
| `visibility` | `hidden` when the tab is in the background. |
| `gesture_age` | Seconds since the last tap or key press, or `none`. A change here alone does not write a line. |

An iPad says it is a Mac in its browser name, so use the address to tell screens apart. Screens behind a reverse proxy all show the proxy's address. The frame sends this only when it opens the server at the same address as the page; see `SMPL_FRM_HOST` in [Environment Variables](Environment-Variables).

## Device settings

Turn the device's own sleep timer off or up as a backup:

| Device | Setting |
|--------|---------|
| Android | Settings → Display → Screen timeout. Or Developer options → Stay awake, which keeps the screen on while charging. |
| iPad | Settings → Display & Brightness → Auto-Lock → Never. See also [iPad](#ipad). |
| Amazon Fire | Settings → Display → Screen timeout. |

Keep the device plugged in. A screen that never sleeps drains a battery in hours.

## Kiosk browsers

A kiosk browser opens one page fullscreen and stops people from leaving it.

- **Android:** a kiosk app such as Fully Kiosk Browser can open smplFrm on boot, keep the screen on, and hide the system bars.
- **iPad:** Guided Access (Settings → Accessibility → Guided Access) locks the iPad to the open app. Start it from the home-screen frame with a triple-click of the side or home button.

## Raspberry Pi

Start Chromium in kiosk mode, pointed at your server:

```bash
chromium --kiosk --noerrdialogs --disable-infobars http://<server-ip>:8321
```

Older Raspberry Pi OS releases name the browser `chromium-browser`. To start it on boot, add the command to your desktop's autostart.

Also turn screen blanking off: `sudo raspi-config` → Display Options → Screen Blanking → No.
