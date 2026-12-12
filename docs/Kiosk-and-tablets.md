# Kiosk and tablets

An old tablet, phone or a Raspberry Pi with a screen makes a good frame. This page covers keeping the screen on and hiding the browser bars.

## What smplFrm does on its own

- **Keeps the screen on.** The frame asks the browser for a screen wake lock when it loads, again on your first tap, and again each time you come back to the tab.
- **Falls back to a hidden video.** Where the browser cannot give a wake lock (a plain `http://` address on your network, or an older iPad), the frame plays a tiny silent video you cannot see. Most browsers keep the screen on while a video plays. Some only start it after one tap, so tap the frame once after it loads.
  - **iPad over plain http is not supported yet.** On an iPad Air (3rd generation) with iPadOS 26.7.3 and Safari, over plain `http://`, the screen still went to sleep in fullscreen. Until a fix lands, set Settings → Display & Brightness → Auto-Lock → Never on an iPad used only as a frame, or serve smplFrm over `https://` so the wake lock is used.
- **Fullscreen button.** A small expand icon sits under the logo in Classic and above the logo in Gallery. Tap it, or press Tab to reach it and then Enter, to hide the browser bars. Tap it again, or press Esc, to leave fullscreen. The button is not shown in browsers that cannot go fullscreen, such as Safari on iPhone.
- **Add to Home Screen.** Adding the frame to the home screen (Chrome menu → Add to Home screen, or Safari Share → Add to Home Screen) opens it fullscreen, with no browser bars.

## Why HTTPS helps

Browsers only give a wake lock to a secure page: `https://`, or `http://localhost` on the device itself. Most frames open smplFrm as `http://<server-ip>:8321`, which is not secure, so they use the video fallback. The fallback works in most browsers, but the wake lock is more reliable and uses less power.

To get the wake lock on a network address, use one of these:

- Put smplFrm behind a reverse proxy that serves HTTPS, such as Caddy or Nginx with a certificate.
- On a Raspberry Pi that runs smplFrm itself, open `http://localhost:8321`.
- In Chrome on Android, open `chrome://flags/#unsafely-treat-insecure-origin-as-secure`, add `http://<server-ip>:8321`, and restart Chrome. This tells Chrome to treat that one address as secure.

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
