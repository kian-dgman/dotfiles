-- #######################################################################################
-- MY OWN HYPRLAND CONFIG
-- #######################################################################################

-- Refer to the wiki for more information.
-- https://wiki.hypr.land/Configuring/Start/

-- You can (and should!!) split this configuration into multiple files
-- Create your files separately and then require them like this:
-- require("myColors")

------------------
---- MONITORS ----
------------------

require("monitors")
require("workspaces")

hl.config({
	xwayland = {
		force_zero_scaling = true,
	},
})

---------------------
---- MY PROGRAMS ----
---------------------

-- Set programs that you use
local terminal = "kitty"
local fileManager = "thunar"
local browser = "firefox"
local menu = "bash -c 'pkill -INT -x rofi || rofi -show drun &'"
local waybar = "bash -c 'pkill waybar || (cd \"$HOME\" && waybar &)'"
local swaync = "swaync-client -t -sw"
local powerMenu = os.getenv("HOME") .. "/.config/hypr/scripts/hud_menu.py --show power"
local displayMenu = os.getenv("HOME") .. "/.config/hypr/scripts/hud_menu.py --show display"
local chatMenu = os.getenv("HOME") .. "/.config/hypr/scripts/hud_menu.py --show chat"
local monitorSwitch = os.getenv("HOME") .. "/.config/hypr/scripts/monitor_switch.py"
local lockScreen = "loginctl lock-session"
local actions = os.getenv("HOME") .. "/.config/hypr/scripts/swaync_actions.sh"
local screenshot = actions .. " screenshot"
local screenshot_edit = actions .. " screenshot-edit"
local screen_record = actions .. " rec-toggle"
local clipboard = actions .. " clipboard"

local previous = "playerctl previous"
local next_track = "playerctl next"
local pause = "playerctl play-pause"

local brighten = 'brightnessctl -d "platform::kbd_backlight" set +1'
local dim = 'brightnessctl -d "platform::kbd_backlight" set 1-'

-------------------
---- AUTOSTART ----
-------------------

-- See https://wiki.hypr.land/Configuring/Basics/Autostart/
hl.on("hyprland.start", function()
	local hypr_scripts = os.getenv("HOME") .. "/.config/hypr/scripts"
	local monitor_switch = hypr_scripts .. "/monitor_switch.py"
	os.execute("python3 " .. monitor_switch .. " --once")
	hl.exec_cmd("python3 " .. monitor_switch .. " --daemon &")
	hl.exec_cmd("hypridle")
	hl.exec_cmd("systemctl --user start hyprpolkitagent")
	hl.exec_cmd("systemctl --user start --no-block swaync.service")
	hl.exec_cmd(hypr_scripts .. "/autohide/waybar.py &")
	hl.exec_cmd(hypr_scripts .. "/autohide/rofi.py &")
	hl.exec_cmd(hypr_scripts .. "/autohide/swaync.py &")
	hl.exec_cmd(hypr_scripts .. "/workspace_notify.py &")
	hl.exec_cmd(hypr_scripts .. "/osd_notify.py &")
	hl.exec_cmd(hypr_scripts .. "/hud_menu.py &")
	hl.exec_cmd("hyprpaper &")
	hl.exec_cmd("bash -c 'command -v cliphist >/dev/null && { wl-paste --type text --watch cliphist store & wl-paste --type image --watch cliphist store & }'")
	hl.exec_cmd(hypr_scripts .. "/session/restore.sh &")
	hl.exec_cmd(hypr_scripts .. "/session/daemon.sh &")
	hl.exec_cmd("batsignal -e -m 15 -w 20 -c 8 -d 5")
end)

-------------------------------
---- ENVIRONMENT VARIABLES ----
-------------------------------

-- See https://wiki.hypr.land/Configuring/Advanced-and-Cool/Environment-variables/
hl.env("XCURSOR_SIZE", "24")
hl.env("HYPRCURSOR_SIZE", "24")
local nvidia_file = io.open("/proc/driver/nvidia/version", "r")
if nvidia_file then
	nvidia_file:close()
	hl.env("LIBVA_DRIVER_NAME", "nvidia")
	hl.env("__GLX_VENDOR_LIBRARY_NAME", "nvidia")
end
hl.env("ELECTRON_OZONE_PLATFORM_HINT", "auto")
hl.env("QT_QPA_PLATFORMTHEME", "gtk3")

-----------------------
---- LOOK AND FEEL ----
-----------------------

-- Refer to https://wiki.hypr.land/Configuring/Basics/Variables/
hl.config({
	general = {
		gaps_in = 0,
		gaps_out = 0,

		border_size = 0,

		col = {
			active_border = "rgba(ffffffcc)",
			inactive_border = "rgba(595959aa)",
		},

		-- Set to true to enable resizing windows by clicking and dragging on borders and gaps
		resize_on_border = false,

		-- Please see https://wiki.hypr.land/Configuring/Advanced-and-Cool/Tearing/ before you turn this on
		allow_tearing = false,

		layout = "dwindle",
	},

	decoration = {
		rounding = 0,
		rounding_power = 1.00,

		-- Change transparency of focused and unfocused windows
		active_opacity = 1.0,
		inactive_opacity = 1.0,

		shadow = {
			enabled = false,
			range = 4,
			render_power = 3,
			color = 0xee1a1a1a,
		},

		blur = {
			enabled = true,
			size = 3,
			passes = 1,
			vibrancy = 0.1696,
		},
	},

	animations = {
		enabled = true,
	},
})

-- Default curves and animations, see https://wiki.hypr.land/Configuring/Advanced-and-Cool/Animations/
hl.curve("easeOutQuint", { type = "bezier", points = { { 0.23, 1 }, { 0.32, 1 } } })
hl.curve("easeInOutCubic", { type = "bezier", points = { { 0.65, 0.05 }, { 0.36, 1 } } })
hl.curve("linear", { type = "bezier", points = { { 0, 0 }, { 1, 1 } } })
hl.curve("almostLinear", { type = "bezier", points = { { 0.5, 0.5 }, { 0.75, 1 } } })
hl.curve("quick", { type = "bezier", points = { { 0.15, 0 }, { 0.1, 1 } } })

-- Default springs
hl.curve("easy", { type = "spring", mass = 1, stiffness = 400, dampening = 32 })

hl.animation({ leaf = "global", enabled = true, speed = 3, bezier = "easeOutQuint" })
hl.animation({ leaf = "border", enabled = true, speed = 5.39, bezier = "easeOutQuint" })
hl.animation({ leaf = "windows", enabled = true, speed = 4.79, spring = "easy" })
hl.animation({ leaf = "windowsIn", enabled = true, speed = 4.1, spring = "easy", style = "popin 87%" })
hl.animation({ leaf = "windowsOut", enabled = true, speed = 1.49, bezier = "linear", style = "popin 87%" })
hl.animation({ leaf = "fadeIn", enabled = true, speed = 1.73, bezier = "almostLinear" })
hl.animation({ leaf = "fadeOut", enabled = true, speed = 1.46, bezier = "almostLinear" })
hl.animation({ leaf = "fade", enabled = true, speed = 3.03, bezier = "quick" })
hl.animation({ leaf = "layers", enabled = true, speed = 3.81, bezier = "easeOutQuint" })
hl.animation({ leaf = "layersIn", enabled = true, speed = 4, bezier = "easeOutQuint", style = "fade" })
hl.animation({ leaf = "layersOut", enabled = true, speed = 1.5, bezier = "linear", style = "fade" })
hl.animation({ leaf = "fadeLayersIn", enabled = true, speed = 1.79, bezier = "almostLinear" })
hl.animation({ leaf = "fadeLayersOut", enabled = true, speed = 1.39, bezier = "almostLinear" })
hl.animation({ leaf = "workspaces", enabled = true, speed = 1.94, bezier = "almostLinear", style = "fade" })
hl.animation({ leaf = "workspacesIn", enabled = true, speed = 1.21, bezier = "almostLinear", style = "fade" })
hl.animation({ leaf = "workspacesOut", enabled = true, speed = 1.94, bezier = "almostLinear", style = "fade" })
hl.animation({ leaf = "zoomFactor", enabled = true, speed = 7, bezier = "quick" })

-- See https://wiki.hypr.land/Configuring/Layouts/Dwindle-Layout/ for more
-- Note: dwindle.pseudotile was removed in 0.55
hl.config({
	dwindle = {
		preserve_split = true, -- You probably want this
	},
})

-- See https://wiki.hypr.land/Configuring/Layouts/Master-Layout/ for more
hl.config({
	master = {
		new_status = "master",
	},
})

-- See https://wiki.hypr.land/Configuring/Layouts/Scrolling-Layout/ for more
hl.config({
	scrolling = {
		fullscreen_on_one_column = true,
	},
})

----------------
----  MISC  ----
----------------

hl.config({
	misc = {
		force_default_wallpaper = 1, -- Set to 0 or 1 to disable the anime mascot wallpapers
		disable_hyprland_logo = true, -- If true disables the random hyprland logo / anime girl background. :(
	},
})

---------------
---- INPUT ----
---------------

hl.config({
	input = {
		kb_layout = "us",
		kb_variant = "",
		kb_model = "",
		kb_options = "",
		kb_rules = "",

		follow_mouse = 1,
		sensitivity = 0.3, -- -1.0 - 1.0, 0 means no modification.
		scroll_factor = 2,
		repeat_rate = 30,
		repeat_delay = 400,

		touchpad = {
			natural_scroll = true,
		},
	},
})

-- 3-finger horizontal swipe switches workspaces
hl.gesture({
	fingers = 3,
	direction = "horizontal",
	action = "workspace",
})

-- Per-device config
-- See https://wiki.hypr.land/Configuring/Advanced-and-Cool/Devices/ for more
hl.device({
	name = "logitech-mx-master-3s",
	sensitivity = -0.2,
})

---------------------
---- KEYBINDINGS ----
---------------------

local mainMod = "SUPER" -- Sets "Windows" key as main modifier

hl.bind(mainMod .. " + Return", hl.dsp.exec_cmd(terminal))
hl.bind(mainMod .. " + Q", hl.dsp.window.close())
hl.bind(mainMod .. " + E", hl.dsp.exec_cmd(fileManager))
hl.bind(mainMod .. " + B", hl.dsp.exec_cmd(browser))
hl.bind(mainMod .. " + V", hl.dsp.window.float({ action = "toggle" }))
hl.bind(mainMod .. " + D", hl.dsp.exec_cmd(menu))
hl.bind(mainMod .. " + M", hl.dsp.exec_cmd(swaync))
hl.bind(mainMod .. " + N", hl.dsp.exec_cmd(waybar))
hl.bind(mainMod .. " + P", hl.dsp.exec_cmd(displayMenu))
hl.bind(mainMod .. " + A", hl.dsp.exec_cmd(chatMenu))
hl.bind(mainMod .. " + SHIFT + P", hl.dsp.window.pseudo()) -- dwindle
hl.bind("XF86Display", hl.dsp.exec_cmd(displayMenu), { locked = false })
hl.bind(mainMod .. " + J", hl.dsp.layout("togglesplit")) -- dwindle
hl.bind(mainMod .. " + Escape", hl.dsp.exec_cmd(powerMenu))
hl.bind(mainMod .. " + CTRL + L", hl.dsp.exec_cmd(lockScreen))

hl.bind(mainMod .. " + C", hl.dsp.exec_cmd(clipboard))
hl.bind(mainMod .. " + SHIFT + S", hl.dsp.exec_cmd(screenshot))
hl.bind(mainMod .. " + CTRL + S", hl.dsp.exec_cmd(screenshot_edit))
hl.bind(mainMod .. " + SHIFT + R", hl.dsp.exec_cmd(screen_record))
hl.bind(mainMod .. " + SHIFT + comma", hl.dsp.exec_cmd(previous))
hl.bind(mainMod .. " + SHIFT + period", hl.dsp.exec_cmd(next_track))
hl.bind(mainMod .. " + SHIFT + slash", hl.dsp.exec_cmd(pause))

hl.bind(mainMod .. " + ALT + comma", hl.dsp.exec_cmd(dim))
hl.bind(mainMod .. " + ALT + period", hl.dsp.exec_cmd(brighten))

-- Switch workspaces with mainMod + H/L
hl.bind(mainMod .. " + H", hl.dsp.focus({ workspace = "e-1" }))
hl.bind(mainMod .. " + L", hl.dsp.focus({ workspace = "e+1" }))

-- Move current workspace across monitors with mainMod + SHIFT + H/L
hl.bind(mainMod .. " + SHIFT + H", hl.dsp.workspace.move({ monitor = "l" }))
hl.bind(mainMod .. " + SHIFT + L", hl.dsp.workspace.move({ monitor = "r" }))

-- Move focus with mainMod + ALT + H/J/K/L
hl.bind(mainMod .. " + ALT + H", hl.dsp.focus({ direction = "left" }))
hl.bind(mainMod .. " + ALT + J", hl.dsp.focus({ direction = "down" }))
hl.bind(mainMod .. " + ALT + K", hl.dsp.focus({ direction = "up" }))
hl.bind(mainMod .. " + ALT + L", hl.dsp.focus({ direction = "right" }))

-- Resize active window
hl.bind(mainMod .. " + CTRL + left", hl.dsp.window.resize({ x = -20, y = 0, relative = true }))
hl.bind(mainMod .. " + CTRL + right", hl.dsp.window.resize({ x = 20, y = 0, relative = true }))
hl.bind(mainMod .. " + CTRL + up", hl.dsp.window.resize({ x = 0, y = -20, relative = true }))
hl.bind(mainMod .. " + CTRL + down", hl.dsp.window.resize({ x = 0, y = 20, relative = true }))

-- Switch workspaces with mainMod + [0-9]
-- Move active window to a workspace with mainMod + SHIFT + [0-9]
for i = 1, 10 do
	local key = i % 10 -- 10 maps to key 0
	hl.bind(mainMod .. " + " .. key, hl.dsp.focus({ workspace = i }))
	hl.bind(mainMod .. " + SHIFT + " .. key, hl.dsp.window.move({ workspace = i }))
end

-- Special workspace (scratchpad)
hl.bind(mainMod .. " + S", hl.dsp.workspace.toggle_special("magic"))
hl.bind(mainMod .. " + ALT + S", hl.dsp.window.move({ workspace = "special:magic" }))

-- Scroll through existing workspaces with mainMod + scroll
hl.bind(mainMod .. " + mouse_down", hl.dsp.focus({ workspace = "e+1" }))
hl.bind(mainMod .. " + mouse_up", hl.dsp.focus({ workspace = "e-1" }))

-- Move/resize windows with mainMod + LMB/RMB and dragging
hl.bind(mainMod .. " + mouse:272", hl.dsp.window.drag(), { mouse = true })
hl.bind(mainMod .. " + mouse:273", hl.dsp.window.resize(), { mouse = true })

local volume_script = os.getenv("HOME") .. "/.config/hypr/scripts/volume_notify.sh"
local brightness_script = os.getenv("HOME") .. "/.config/hypr/scripts/brightness_notify.sh"

-- Laptop multimedia keys for volume and LCD brightness
hl.bind("XF86AudioRaiseVolume", hl.dsp.exec_cmd(volume_script .. " up"), { locked = true, repeating = true })
hl.bind("XF86AudioLowerVolume", hl.dsp.exec_cmd(volume_script .. " down"), { locked = true, repeating = true })
hl.bind("XF86AudioMute", hl.dsp.exec_cmd(volume_script .. " mute"), { locked = true, repeating = true })
hl.bind("XF86AudioMicMute", hl.dsp.exec_cmd(volume_script .. " mic-mute"), { locked = true, repeating = true })
hl.bind("XF86MonBrightnessUp", hl.dsp.exec_cmd(brightness_script .. " up"), { locked = true, repeating = true })
hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd(brightness_script .. " down"), { locked = true, repeating = true })

-- Requires playerctl
hl.bind("XF86AudioNext", hl.dsp.exec_cmd("playerctl next"), { locked = true })
hl.bind("XF86AudioPause", hl.dsp.exec_cmd("playerctl play-pause"), { locked = true })
hl.bind("XF86AudioPlay", hl.dsp.exec_cmd("playerctl play-pause"), { locked = true })
hl.bind("XF86AudioPrev", hl.dsp.exec_cmd("playerctl previous"), { locked = true })

-- Clamshell lid switch handling
hl.bind("switch:on:Lid Switch", hl.dsp.exec_cmd(monitorSwitch .. " --lid-closed"), { locked = true })
hl.bind("switch:off:Lid Switch", hl.dsp.exec_cmd(monitorSwitch .. " --lid-open"), { locked = true })

--------------------------------
---- WINDOWS AND WORKSPACES ----
--------------------------------

-- See https://wiki.hypr.land/Configuring/Basics/Window-Rules/
-- and https://wiki.hypr.land/Configuring/Basics/Workspace-Rules/

-- Ignore maximize requests from all apps. You'll probably like this.
hl.window_rule({
	name = "suppress-maximize-events",
	match = { class = ".*" },
	suppress_event = "maximize",
})

hl.window_rule({
	-- Fix some dragging issues with XWayland
	name = "fix-xwayland-drags",
	match = {
		class = "^$",
		title = "^$",
		xwayland = true,
		float = true,
		fullscreen = false,
		pin = false,
	},

	no_focus = true,
})

-- Layer rule for Waybar slide-down animation from top
hl.layer_rule({
	name = "waybar-slide",
	match = { namespace = "^waybar$" },
	animation = "slide top",
})

-- Layer rule for Rofi slide animation from left
hl.layer_rule({
	name = "rofi-slide",
	match = { namespace = "^rofi$" },
	animation = "slide left",
})

-- Layer rules for SwayNC Control Center & floating notification popups (opaque, blur-free for speed)
hl.layer_rule({
	name = "swaync-control-center",
	match = { namespace = "^swaync-control-center$" },
	animation = "slide right",
})

hl.layer_rule({
	name = "swaync-notification-window",
	match = { namespace = "^swaync-notification-window$" },
	animation = "popin 85%",
})

-- Layer rule for hardware OSD pill (no animation for instant response)
hl.layer_rule({
	name = "hw-osd-no-anim",
	match = { namespace = "^hw-osd$" },
	no_anim = true,
})

-- Layer rule for HUD menus (power, wifi, bluetooth)
hl.layer_rule({
	name = "hud-menu-no-anim",
	match = { namespace = "^hud-(menu|backdrop)$" },
	no_anim = true,
})

-- Layer rule for workspace OSD pill
hl.layer_rule({
	name = "workspace-osd-anim",
	match = { namespace = "^workspace-osd$" },
	animation = "popin 85%",
})

-- Hyprland-run windowrule
hl.window_rule({
	name = "move-hyprland-run",
	match = { class = "hyprland-run" },

	move = "20 monitor_h-120",
	float = true,
})

-- Display Settings (nwg-displays) floating dialog
hl.window_rule({
	name = "display-settings-float",
	match = { class = "^nwg-displays$" },

	float = true,
	center = true,
	size = "960 640",
	border_size = 1,
})
