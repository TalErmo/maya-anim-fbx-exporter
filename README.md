# Maya Animation FBX Exporter

A one-click export tool I designed for the animation pipeline of **Sky Survivors**, a Unity ECS game made by a team of six. The Python was written by Claude from my specification; I tested it on our production rigs and refined the rules.
Animators select the root joint and press **Run Export**; the tool makes sure what reaches Unity has the hierarchy the game expects.

## What it does

1. **Validates the joint hierarchy** against a saved reference (hashed), so a renamed or missing joint is caught in Maya instead of breaking the animation in the engine.
2. **Bakes** constraints and simulation onto the joints.
3. **Cleans the rig**: removes constraints, IK handles, pair blends and controller curves.
4. **Exports FBX** with fixed settings (binary, Unity-friendly).
5. **Undoes** the destructive steps afterwards, so the working scene stays intact.
6. **Writes a log** of every export.

## Usage

Maya 2020+. Open the Script Editor (Python tab), run `anim_fbx_exporter.py`, select the root joint in the window and click **RUN EXPORT**.
Exports go to `<Maya project>/exports/animation` by default (see the configuration block at the top of the file).

## Context

Part of my technical art work on Sky Survivors: more at [talartcraft.com](https://talartcraft.com/work/sky-survivors/).
