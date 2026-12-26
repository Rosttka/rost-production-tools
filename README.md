# Rost Production Tools 4.4

Blender 5.2 add-on (Cycles): STEP pipeline, CAD Auto-Rig, Rost Light Rig, **Reveal Passes** (shell-to-glass reveal: gradient mask with plane or shape control, `alternative` / `line` view layers, wireframe collection, editable compositor, multilayer EXR), **Render Passes** (multi-view-layer render with per-pass DoF / alpha / path and quality presets), HUD graphics (Callout, Measure, Section, Volume Cut, FUI), Proximity Alpha, Gradient Mask and scene utilities. Callout, Measure, FUI, Section and Volume Cut have presets (look only, never animation). All panels live in the N-panel tab **Rost Tools**. Also: **Wet Weather** (rain, drips, puddles), and the Section / Volume Cut border can be rendered on a separate `txt` view layer.

## Installation

1. Download `rost_production_tools_4.4.0.zip` (it contains the `rost_production_tools` folder with the add-on and all its libraries).
2. Blender → Edit → Preferences → Add-ons → ⌄ (top right) → **Install from Disk…** → pick the zip.
3. Enable **Rost Production Tools** in the list.

The add-on is a package: `rost_production_tools/__init__.py`, `render_passes.py`, `reveal_passes.py` and `rost_production_tools/library/` (HUD libraries, node groups, Proximity Alpha and Gradient Mask assets, Callout, Section and Text Reveal presets). Nothing outside that folder is needed for the HUD tools, Reveal Passes, Render Passes, Proximity Alpha, Gradient Mask and CAD Auto-Rig.

Optional paths in the add-on preferences (empty = default location):

| Field | Default |
|---|---|
| HUD Library | `library/HUD` inside the package |
| Light Rig presets folder | Blender user presets |
| STEP Pipeline folder | `library/EXM_Pipeline` in the package (not bundled) |
| HUD and Text Reveal presets folder | `<user scripts>/presets/`: `rost_hud_callout`, `rost_hud_elements` (Measure, FUI), `rost_hud_section`, `rost_hud_volumecut`, `rost_text_reveal` |

STEP Pipeline also needs the CADder add-on and the pipeline scripts (`exm_pipeline.py`, `exm_rig.py`, …).

## Source layout

```
rost_production_tools/        add-on package (zip this folder)
  __init__.py
  render_passes.py
  reveal_passes.py
  glass_reveal.py
  text_reveal.py
  hud_look.py                 HUD presets (look only)
  wet_weather.py
  cut_line.py
  library/
    HUD/                      HUD_Elements, HUD_FUI, HUD_Section, HUD_Style, HUD_VolumeCut,
                              Callout_Presets/, Section_Presets/, TextReveal_Presets/
    PT_NodeGroups_and_Mats.blend
    fx_data.blend
    GN_Proximity_Mask.blend
    TextReveal.blend
    WetWeather.blend
docs/                         guides (GitHub Pages)
  guide.html                  Ukrainian
  guide_en.html               English
  img/
```

## Guide

Step-by-step guide with screenshots:

- English: https://rosttka.github.io/rost-production-tools/guide_en.html
- Українська: https://rosttka.github.io/rost-production-tools/guide.html

The **?** button in the Production Tools header opens the English guide. The add-on interface is in English; the screenshots in the guides may still show the earlier labels until they are retaken.
