# Settings

The settings modal is opened by clicking the SmplFrm icon on the display, or by pressing Tab to focus it and then Enter. Where the icon sits depends on the active theme (see [Available themes](#display)): bottom-right in Gallery, where it is faint until you hover over or focus it. The tabs are a menu down the left side of the window: Display, Images, Library, Filters, Presets, Frames, Groups, Plugins, Tasks, Account, and About. The window reopens on the tab you left it on. Before any of that, the window asks you to [log in](#logging-in).

On a narrow screen, under 768 pixels wide, the menu is one button that shows the name of the tab you are on. Tap it to open the list, then tap a tab to go there and close the list.

### Which config you are editing

The **Editing** picker above the tabs names the config the Display, Images, Library, Filters and Plugins tabs change. It opens on the config this frame shows, marked **(this frame)**; the default config is marked **(default)**, or **(this frame, default)** when they are the same. The list shows this frame's config first, then the default config, then the rest. Pick another config to change it from this frame. Picking changes nothing by itself: this frame keeps showing its own config, and no frame group moves. To change which config ungrouped frames show, use **Make default** on the Presets tab. Picking another config drops edits you have not saved. Each time the window opens, the picker starts on this frame's config again. The picker is hidden on the Frames, Groups, Presets, Tasks and About tabs.

**Cache Timeout** and **Date From File Path** apply to every frame and come from the default config. While another config is picked, they show the default config's values, greyed out, with the line **Set by the default config.** under each. Its **Edit default config** link switches the picker to the default config. If the default config cannot be read, the fields are empty and the line adds **(default config unavailable)**. Saving another config from the settings window leaves these two values as they were.

The mouse cursor hides after 30 seconds without movement and comes back as soon as the mouse moves or clicks. It always stays visible while the settings modal is open.

## Logging in

Tapping the icon first asks the server who you are. While it asks, the window shows only a spinner. What comes next depends on the answer:

- **You are logged in:** the settings open.
- **The server has an account:** a login form with **Email** and **Password**. A wrong email or password shows the server's message under the fields, and it stays until you change a field or press **Log in** again. After 5 wrong passwords in 15 minutes the email is locked for 15 minutes, and the form says `Too many tries. Try again in about N minutes.`
- **The server has no account yet:** the setup steps. Step 1 asks for the setup code that the server prints in its log at each start (`docker compose logs smpl_frm`; the code ignores case, spaces and dashes). Step 2 asks for your email address, which is your login name. Step 3 asks for a password; the eye button next to the field shows what you typed. Setup ends at the login form with your email filled in. Reloading the page in the middle of setup starts again at step 1, and so does a step that reports `Setup stopped.`
- **The server does not answer:** one line and a **Try again** button.

The settings icon is always shown, and the frame keeps showing photos whether or not anyone is logged in. **Log out** sits in the window header next to the close button on every tab once you are logged in. Closing the window does not log you out: a login lasts 7 days unused, or 30 days from the login, so on a wall display tap **Log out** before you leave it.

Opening smplFrm by any address other than the one set in `SMPL_FRM_PROTOCOL`, `SMPL_FRM_HOST` and `SMPL_FRM_EXTERNAL_PORT` (plain `http` while the protocol is `https://`, or an IP address while the host is a name) makes login and setup answer `This address does not match the server's address setting. Open the address you set up.` Open the address you set up and start again. See [Choosing SMPL_FRM_HOST](Environment-Variables#choosing-smpl_frm_host).

Until the older routes are denied in a later release, the login is a gate in the window only: a script can still read and change everything without one.

## Error Messages

When something fails, smplFrm reports it rather than failing quietly:

- A failed save shows the reason in a message bar below the modal buttons.
- A section that could not load shows a message in place of its content.
- A failed action, such as deleting or activating a preset, shows a brief message in the bottom-right corner. The list is left as it was, so it never implies a change that did not happen.

If your current settings could not be loaded, Save is disabled and the form says so. This is deliberate: the form would otherwise be blank, and saving it would overwrite your real settings. Close and reopen the modal to try loading again.

Where the server explains why a request was rejected, that explanation is shown as-is. Unexpected server faults show a generic message instead.

Requests are also rate-limited. When that happens a separate notice appears explaining how to [raise the limit](Environment-Variables#security), and no other error message is shown for the same request.

## Display

The Display tab controls what information is shown on the photo frame overlay.

![Display Settings](images/settings/displaySettings.png)

| Setting | Description |
|---------|-------------|
| Show Photo Date | Display the date (Month, Year) of the photo. See [Photo dates](#photo-dates) for where it comes from. A photo with no date shows only the camera icon. |
| Date From File Path | Use only the file path (YYYY/MM) for the photo date, and ignore EXIF data. See [Photo dates](#photo-dates). Takes effect only on the default config. |
| Show Date And Time | Display the current date and time. |
| Timezone | Timezone for the clock display. Searchable input with all IANA timezones. The [nightly rescan](#nightly-rescan) uses `SMPL_FRM_TIMEZONE` instead. |
| Theme | Visual theme for the display and settings panel. Populated from the server's theme registry. Takes effect on reload after saving. |

Available themes:

| Theme | Status | Settings icon | Description |
|-------|--------|---------------|-------------|
| Gallery | Default | Bottom-right, faint until hovered or focused | A wall label in the bottom-left corner over a soft shadow at the bottom of the photo, and a settings panel docked to the left edge. |

**Upgrading from 0.7.0:** the Classic theme is removed. Configs still set to Classic switch to Gallery on first start, and the settings icon moves from the top-left to the bottom-right. See [Upgrade notes](Docker#next-release).

## Images

The Images tab controls image display timing, effects, and processing.

![Images Settings](images/settings/imagesSettings.png)

### Timing

| Setting | Description | Range |
|---------|-------------|-------|
| Refresh Interval | How long to display an image (milliseconds). | 5 – 300 |
| Transition Time | How long the transition between images takes (milliseconds). | 1000 – 300000 |

### Effects

| Setting | Description |
|---------|-------------|
| Zoom Effect | Enables slow zoom animation on images (1.0x to 1.2x scale over display duration). |
| Transition Type | Image transition effect: Random, Fade, Slide Left, Slide Right, Zoom, or None. |
| Fill Mode | How to fill aspect ratio gaps: Blur (blurred background), Border (replicate edges), or Zoom to Fill. |

## Library

The Library tab provides cache configuration and maintenance tasks for managing the photo library.

![Library Settings](images/settings/librarySettings.png)

### Cache

| Setting | Description | Range |
|---------|-------------|-------|
| Cache Timeout | How long (in seconds) a processed image stays in the cache before being evicted. Takes effect only on the default config. | 0 – 604800 |

### Maintenance

These actions run asynchronously in the background. A progress toast appears in the bottom-right corner while a task is running.

| Action | Description |
|--------|-------------|
| Reset Image Count | Resets the view count for all images back to zero. This causes the display rotation to start fresh. |
| Clear Cache | Clears all cached processed images. Images will be re-processed on next display. |
| Rescan Library | Re-scans the configured library directories for new, removed, or restored images. The library is also rescanned every night, at 03:00 by default; see [Tasks](#tasks). |

When the scan finds no photos and filtering is off, the frame shows **No photos found** with each folder it looks in and the file types it reads (`SMPL_FRM_IMAGE_FORMATS`, any case). The message goes away by itself once a rescan finds a photo.

The folder paths are in the frame's page source on every load, even while photos show. Anyone who can open the frame can read them, not only people who see the screen.

### Photo dates

Each scan reads a date for every photo. With **Date From File Path** off, it uses the first of these that holds a valid date:

1. EXIF `DateTimeOriginal` (when the photo was taken)
2. EXIF `DateTimeDigitized`
3. EXIF `DateTime` (often when the file was last edited)
4. A `YYYY/MM` folder in the photo's path, for example `2024/06/beach.jpg`
5. No date

With **Date From File Path** on, only step 4 is used, else no date.

Blank or zero values, such as `0000:00:00 00:00:00`, are skipped. The file's modified time is never used.

A photo with no date is still shown. With **Show Photo Date** on, its date line shows only the camera icon. Each rescan reads the dates again, so an edited photo can move to the month it was taken.

### Photos that are skipped

If one photo can't be read (for example, a damaged file), the scan logs it, skips it, and goes on with the rest. A skipped photo keeps the state it had before the scan: a new photo is not added, a shown photo stays shown, and a hidden photo stays hidden. The next **Rescan Library** tries it again.

To see what was skipped, check the server log (in Docker: `docker compose logs smpl_frm`):

- `Skipped image <path>` with the error, once per photo.
- `Library scan finished: N of M photo(s) skipped` at the end of each scan.

The [Tasks](#tasks) tab shows the scan as **completed** when at least one photo was read. If every photo was skipped, it shows **failed** with the number skipped. A scan that can't run at all, such as when the database is unreachable, also shows **failed**.

### When the scan finds no photos

If a scan finds no photos at all while the frame already has photos, it hides nothing. The task shows **failed** with "No photos found; the library may not be mounted." and the server log has a WARNING with the number of library folders. This usually means a network share or disk was not mounted or not readable at that moment. Fix the mount, then run **Rescan Library**. This applies to every scan: at start, nightly and manual. A new, empty library still shows **completed**.

The guard covers only a scan that finds nothing. If a folder is partly readable and some photos are found, photos that were not found are hidden as missing, as before. They come back on the next scan that finds them.

## Filters

The Filters tab chooses which photos the frame shows, using the keyword tags embedded in your photos. Tags are read from each photo's EXIF, IPTC, and XMP metadata (for example, keywords set in Lightroom, Apple Photos, digiKam, or Windows Explorer) every time the library is scanned.

![Filters Settings](images/settings/filterSettings.png)

| Control | Description |
|---------|-------------|
| Filtering | Turns filtering on or off for the config in the **Editing** picker. Off (the default) shows every photo. On shows only photos matching that config's filter; with no filter, every photo is shown. Turning it off keeps the filter, so turning it on again filters right away. Takes effect immediately, also on a built-in preset, with no copy. |
| Name | The filter name. |
| Description | An optional description. |
| Rules | How many rules the filter has. |
| Status | "Active" badge for the filter the picked config uses, or an "Activate" button that makes the picked config use it. Activate is disabled until the filter has at least one rule. |
| Actions | Edit opens the filter. Delete (×) removes it; the picked config's filter shows a lock icon instead. A filter that any config uses can't be deleted, even with Filtering off there: remove it from every configuration that uses it first. The error message names those configs. To free it from one: pick that config in **Editing**, open the filter here, clear **Active**, and **Save**. |

Use **+ New Filter** to create one. Paginated with 5 per page.

### Editing a filter

![Filter Detail](images/settings/filterDetail.png)

| Setting | Description |
|---------|-------------|
| Name | Required. Must be different from every other filter's name. |
| Description | Optional. |
| Active | Makes the picked config use this filter, replacing its previous one; clear it to make that config use none. It is used while Filtering is on. Disabled until the filter has a rule. |

The Rules table lists the tags in the filter. A photo matches when it has **any** of them. Use Edit to change a rule's tag, × to remove it, and **+ Add Rule** to add one. Deleting the last rule of the active filter keeps it active, so the frame shows no photos until you add a rule or turn filtering off.

Click **Save** to save the name, description, and Active setting, and **Back** to return to the list. A new filter must be saved before rules can be added.

### Adding a rule

![Filter Rule Editor](images/settings/filterRuleEditor.png)

Pick a tag and click **Save**. The Photos column shows how many photos carry each tag. Only tags found by a library scan are listed; if the list is empty, run **Rescan Library** on the Library tab first.

### Behavior

- Tag matching ignores case and spacing: `Family`, `FAMILY`, and ` family ` are the same tag.
- Filters only change which photos are shown. The library scan still reads every photo, so new tags appear without changing any filter.
- After any filter change, closing settings reloads the frame so the new selection takes effect.
- When filtering is on and no photo shows, the frame shows **No photos match this filter** with the filter's name. Edit or turn off the filter, add photos with its tags and rescan, or add photos to the library folder if it is empty. The frame can't tell an empty folder from a filter that matches nothing, so this card covers both.

## Presets

The Presets tab displays all configuration presets and custom configs. It sets the default config and manages custom ones. The default config is the one every frame outside a frame group shows. Configs are sorted with the default config first, then system-managed presets, then custom configs. Paginated with 5 per page.

![Presets Settings](images/settings/presetSettings.png)

| Column      | Description                                                                                      |
|-------------|--------------------------------------------------------------------------------------------------|
| Name        | The config name. Editable inline for custom configs.                                             |
| Description | A brief description. Editable inline for custom configs.                                         |
| Status      | A dot and **Default** for the default config, or a **Make default** button for the others.     |
| Delete      | Delete button (×) for custom configs that are not the default. Lock icon for system-managed configs and the default config. |

### Behavior

- **Make default** reloads the page with the new default config applied. It changes every frame that is not in a frame group; a frame in a group shows its group's config.
- **Each config keeps its own filter and Filtering switch.** Changing the default config changes which photos are shown, as well as how they look.
- **Editing settings** (Display, Images, Library tabs) of a system-managed config automatically creates a custom copy. The original preset is never modified. Frame groups that showed the preset move to the copy, so their frames show the edit too.
- **Deleting a config** that a frame group shows is refused until the group shows another config. Groups are managed on the [Groups](#groups) tab.
- **Other frames pick up a change by themselves.** Each frame checks about once a minute whether the config it shows, its group or its flags changed, and reloads at its next photo change. If the settings window is open on that frame, it waits and shows **Settings changed elsewhere** with a **Reload now** button. It reloads at the next photo after the window closes. A settings window left untouched for 10 minutes closes by itself so the frame can reload.
- **System-managed presets** (prefixed with `smplFrm`) cannot be edited or deleted. They are synced from JSON files on app startup.
- **Custom configs** can be renamed, have their description edited, and be deleted (unless it is the default config).
- A maximum of 10 configs can exist at a time.

## Frames

The Frames tab lists the frames that have opened this server and lets you name them, set their device type, and put them in frame groups. A frame is one browser on one device that opened the frame page. Groups are managed on the [Groups](#groups) tab.

A frame with no group shows the default config. A frame in a group shows its group's config, so a group is how several frames share a look that differs from the default config.

### Frames

Paginated with 5 per page.

| Column | Description |
|--------|-------------|
| Name | The frame name. A new frame gets a name from its device type and browser, such as **Tablet (Safari) 4KQ7MZ**. |
| Group | The frame's group, or **None** when it shows the default config. |
| Health | **OK** when the frame was seen recently. **Stale** when it has not been seen for longer than three photo intervals or two minutes, whichever is longer: its page may be closed or the device off. **Asleep** when it was seen recently but its page is hidden. A dash when the status could not be read. |
| Last seen | When the frame last asked this server for anything, in your browser's time zone, or **Never**. |
| Actions | **Edit** opens the frame. |

Health and last seen are read once per frame in the list, so a page of frames makes one extra request per row.

### Editing a frame

| Field | Description |
|-------|-------------|
| Name | Required, up to 100 characters. Must be different from every other frame's name. |
| Description | Optional, up to 200 characters, such as where the frame hangs. |
| Device type | Phone, Tablet, Desktop, TV or Unknown. It is read from the browser when the frame first opens. An iPad often reads as Desktop; change it here. Picking a device type fills in that type's usual **Keep awake** and **Touch enabled** switches (all on, except a TV, which has touch off). You can change the switches afterwards. |
| Keep awake | Keeps the frame's screen on. Turn it off for a device that should sleep. |
| Touch enabled | Whether touch is turned on for this frame. Nothing uses it yet. |
| Group | **None (shows the default config)**, or one of the groups. This is the only place a frame joins or leaves a group. A group the list could not show appears as **Unknown group**; it stays selected, so saving does not remove the frame from it. |

**Save** stores all fields at once. **Back** returns to the list. The frame itself picks up the change within about a minute and reloads at its next photo change. Closing the settings window after a save reloads this frame at once, as other saves do.

### Notes

- Anyone who can reach the server can change frames and groups. There is no sign-in yet.
- Frames cannot be approved, blocked or removed from this tab yet.

## Groups

The Groups tab lists the frame groups and lets you create, edit and delete them. A frame joins a group on the [Frames](#frames) tab.

Paginated with 5 per page, in name order.

| Column | Description |
|--------|-------------|
| Name | The group name. |
| Config | The config every frame in the group shows. **(default)** marks the default config. |
| Frames | How many frames are in the group. |
| Actions | **Edit** opens the group. Delete (×) removes it. |

Use **+ New Group** to create one. The group form has a **Name** (required, up to 100 characters, different from every other group's name) and a **Config** (required; it starts on the default config). The form says how many frames the group has. It cannot add or remove frames: open a frame and set its **Group** field.

Delete (×) asks first: **Delete the group NAME? Its frames move to the default config.** Choose **Delete group** to go on or **Keep group** to cancel. Deleting a group never deletes its frames: they stay, with no group.

### Notes

- A config that a group shows cannot be deleted on the Presets tab until the group shows another config.

## Plugins

The Plugins tab shows all registered plugins with enable/disable toggles and per-plugin configuration.

![Plugins Settings](images/settings/pluginsSettings.png)

| Column | Description |
|--------|-------------|
| Name | The plugin name. |
| Description | Brief description of the plugin. |
| Configure | Opens the plugin's settings form. |
| Enabled | Toggle to enable or disable the plugin. Saved with the main Save button, on the config being edited. A frame in a group uses its group's config, so a plugin can be on for some frames and off for others. The plugin's own settings below are shared by every frame. |

### Configure

Clicking Configure opens a detail view with plugin-specific settings. The form fields are defined by each plugin's schema.

![Plugin Configure](images/settings/pluginConfigure.png)

#### Spotify

| Setting | Description |
|---------|-------------|
| Client ID | Spotify API client ID. Masked by default with reveal toggle. |
| Client Secret | Spotify API client secret. Masked by default with reveal toggle. |

See [Spotify Developer](https://spotipy.readthedocs.io/en/latest/#getting-started) for setup instructions. Configure the Spotify application redirect URI as `{SMPL_FRM_PROTOCOL}{SMPL_FRM_HOST}:{SMPL_FRM_EXTERNAL_PORT}/api/v1/plugins/spotify/callback`.

Spotify refresh tokens expire six months after authorization. When a token expires, the frame displays an amber **Reconnect Spotify** link instead of retrying the expired token. Start and finish the connection flow in the same browser session so the callback can validate its one-time security state.

#### Weather

| Setting | Description |
|---------|-------------|
| Coordinates | Lat,Long for weather location. Use 📍 button to open [latlong.net](https://www.latlong.net) for coordinate lookup. |
| Temperature | Temperature unit: F (Fahrenheit) or C (Celsius). |
| Precipitation | Precipitation unit: in (inches) or mm (millimeters). |
| Wind Speed | Wind speed unit: mph, kmh, kn, or ms. |

[Weather data by Open-Meteo.com](https://open-meteo.com)

The displayed temperature advances every 15 minutes, showing the sample for the quarter hour that has just elapsed. Only some of Open-Meteo's weather models publish native 15-minute data; elsewhere, including at the default coordinates, these values are interpolated from the hourly forecast. The value for the current hour is shown only when no 15-minute sample is available, such as from weather data cached before an upgrade, until the next refresh.

If weather data cannot be retrieved, the weather slot on the frame shows a temperature glyph with a warning glyph rather than going blank, so an unavailable plugin is distinguishable from a disabled one. The indicator clears when the page next reloads.

## Tasks

The Tasks tab displays a history of background tasks. Each row shows the task type, status, progress, and creation date. Tasks are sorted newest-first and paginated with 5 per page.

![Task Settings](images/settings/taskSettings.png)

| Column   | Description                                            |
|----------|--------------------------------------------------------|
| Type     | The task name (e.g. Clear Cache, Rescan Library).      |
| Status   | Current state: pending, running, completed, or failed. |
| Progress | Completion percentage (0–100%).                        |
| Created  | Date and time the task was created.                    |
| Delete   | Delete a task.                                         |

Each row includes a delete button (×) that deletes the task. If the task is currently running, it will self-cancel on its next progress check.

A Rescan Library task can be completed while some photos were skipped. See [Photos that are skipped](#photos-that-are-skipped).

Only one task of each type can be pending or running at a time. Attempting to start a duplicate will show an error in the toast.

Image preload tasks are created automatically as photos are queued for display. Only the 10 most recent are kept, and older ones are removed automatically.

Tasks that were created more than 7 days ago will be deleted.

### Nightly rescan

The library is rescanned on a schedule, so photos copied into the folder show up without a restart. The default is 03:00 every night in `SMPL_FRM_TIMEZONE`. Change it, or turn it off, with [`SMPL_FRM_LIBRARY_RESCAN_SCHEDULE`](Environment-Variables#application). Each run appears here as a **Rescan Library** task, like a manual rescan. The schedule follows the `SMPL_FRM_TIMEZONE` variable; the Timezone control on the Display tab does not change it. Celery beat starts the run, so beat must be running (the `beat` service, or one container with no role; see [Docker](Docker)). A changed schedule takes effect when beat restarts.

A nightly run that finds no photos while the frame has some hides nothing and shows **failed**; see [When the scan finds no photos](#when-the-scan-finds-no-photos).

Only one scan runs at a time. If a scan is already running, the nightly run is skipped and the server log says `Library scan skipped`. A **Rescan Library** clicked while a scan runs shows the duplicate error; if one still slips in, its task shows **failed** with "Skipped: another library scan was already running."

A scan cut off by a crash or restart is marked **failed** when the next scan starts. The next scan can start once the old one's lock expires, at most 10 minutes after the crash. So after an unclean stop (a kill, an out-of-memory stop or a power cut during a scan), the scan at worker start can be skipped, and the old task can show **running** until the next scan. To scan sooner, delete the old task, wait 10 minutes, then click **Rescan Library**; or wait for the nightly run. A clean stop releases the lock, so the start scan runs as usual.

## Account

The Account tab shows who you are logged in as and the groups you are in.

### Change password

Enter the current password and a new one, then **Change password**. The new password field has the eye button. If the server refuses a password, it says why under the fields. The button is off while the request runs. After a change, every other login of yours ends.

### Sessions

The list shows each login of yours, five to a page: when it was **Last seen** and **Created**, the **IP** address it came from, and the **Browser** text it sent (long text is cut off; hold the pointer over it for the whole text). Behind a reverse proxy every IP is the proxy's. You can have 20 logins at most; starting a 21st ends the one unused longest.

**End** asks first. Ending the session you are using logs you out here, and the window shows the login form. There is no mark on your own row, so the text in the question is the warning.

## About

The About tab displays general information about smplFrm and the current application version.
