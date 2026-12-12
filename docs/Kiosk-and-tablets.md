# Kiosk and tablets

An old tablet, phone or a Raspberry Pi with a screen makes a good frame. This page covers keeping the screen on and hiding the browser bars.

## What smplFrm does on its own

- **Keeps the screen on.** The frame asks the browser for a screen wake lock when it loads, again on your first tap, and again each time you come back to the tab.
- **Falls back to a hidden video.** Where the browser cannot give a wake lock (a plain `http://` address on your network, or an older iPad), the frame plays a tiny silent video you cannot see. Most browsers keep the screen on while a video plays. Some only start it after one tap, so tap the frame once after it loads.
  - **iPad over plain http is not supported yet.** On an iPad Air (3rd generation) with iPadOS 26.7.3 and Safari, over plain `http://`, the screen still went to sleep in fullscreen. Until a fix lands, set Settings → Display & Brightness → Auto-Lock → Never on an iPad used only as a frame, or serve smplFrm over `https://` so the wake lock is used.
  - **A fix is being tried.** A first try added a silent audio track to the video. It did not work: the log showed the video playing in fullscreen, and the iPad still slept. Safari keeps the screen on only for a video that has sound, is not muted, and does not loop. So the video now starts over by hand instead of looping, and plays its silent track unmuted after your first tap. Until that tap it plays muted, which keeps most other browsers awake but not Safari. This has not yet been confirmed on that iPad; this note changes once it has.
  - **Side effects of the unmuted video.** It makes no sound. On an iPad it may still pause music playing on the iPad itself, and may show up under Now Playing in Control Center.
- **Reports what each screen is doing.** The frame tells the server whether it holds a wake lock, whether the video plays, and whether it is fullscreen. The server writes one line to its log each time that changes for a screen. See [Why did my screen go dark?](#why-did-my-screen-go-dark).
- **Fullscreen button.** A small expand icon sits under the logo in Classic and above the logo in Gallery. Tap it, or press Tab to reach it and then Enter, to hide the browser bars. Tap it again, or press Esc, to leave fullscreen. The button is not shown in browsers that cannot go fullscreen, such as Safari on iPhone.
- **Add to Home Screen.** Adding the frame to the home screen (Chrome menu → Add to Home screen, or Safari Share → Add to Home Screen) opens it fullscreen, with no browser bars.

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
... [INFO] smplfrm.middleware.display_status: X-Smplfrm-Display ip=192.168.1.20 ua='Mozilla/5.0 (Macintosh; ...)' secure_context=0;wake_lock_api=0;lock=none;video=playing;video_time=advancing;video_muted=0;video_loop=manual;video_visible=1;fullscreen=1;standalone=browser;visibility=visible;gesture_age=42
```

A line is written only when something changes, so the last line before the screen went dark shows its state.

| Field | Means |
|-------|-------|
| `secure_context` | `1` on `https://` or `localhost`. The wake lock needs it. |
| `wake_lock_api` | `1` when the browser has the wake lock. |
| `lock` | `held`, `none`, or `refused:<reason>`. |
| `video` | `none` (not needed), `playing`, `paused`, `blocked:<reason>` (tap the frame once), or `error:<code>`. |
| `video_time` | `advancing` when the video is really moving, `stalled` when it is not. |
| `video_muted` | `1` while the video is muted. Safari needs `0`: tap the frame once. |
| `video_loop` | `manual` when the video starts over by hand. `attr` means an old version that loops, which Safari ignores. |
| `video_visible` | `1` when the video is shown and fills enough of the screen. |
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
| iPad | Settings → Display & Brightness → Auto-Lock → Never. |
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
