"""
=============================================================================
DRG Animation FBX Exporter
Technical Artist Tool | Maya 2020+
=============================================================================
A robust, non-destructive FBX export pipeline for Unity animation files.
Validates joint hierarchy, bakes simulation, cleans rig, and exports FBX.

USAGE:
    1. Run the script in Maya's Script Editor (Python tab).
    2. A UI window will appear — select Root Joint and click RUN EXPORT.
    No editing required.
=============================================================================
"""

import maya.cmds as cmds
import maya.mel as mel
import json
import os
import hashlib
import datetime
import traceback


# =============================================================================
# CONFIGURATION — Paths default to <Maya project>/exports/animation; change them here if needed
# =============================================================================

# Folder where exported FBX files will be saved
OUTPUT_DIR = os.path.join(cmds.workspace(q=True, rootDirectory=True), "exports", "animation")

# Path to save/load the joint hierarchy reference JSON
HIERARCHY_REFERENCE_PATH = os.path.join(OUTPUT_DIR, "LOG", "hierarchy_reference.json")

# Path to save the export log file
LOG_OUTPUT_PATH = os.path.join(OUTPUT_DIR, "LOG", "export_log.txt")

# FBX export format: "binary" or "ascii"
FBX_FORMAT = "binary"

# Suffix added to exported FBX file (based on scene name)
FBX_SUFFIX = "_anim"

# If True, the script will undo all destructive operations after export
# Recommended: True (non-destructive workflow)
AUTO_UNDO_AFTER_EXPORT = True

# =============================================================================
# CONSTANTS — Do not modify unless you know what you're doing
# =============================================================================

CONSTRAINT_TYPES = [
    "orientConstraint",
    "pointConstraint",
    "parentConstraint",
    "aimConstraint",
    "scaleConstraint",
    "poleVectorConstraint",
    "geometryConstraint",
    "normalConstraint",
    "tangentConstraint",
]

CLEANUP_NODE_TYPES = ["pairBlend", "ikHandle", "ikEffector", "nurbsCurve"]

REPORT_LINES = []  # Global report accumulator


# =============================================================================
# REPORTING UTILITIES
# =============================================================================

def report(message, level="INFO"):
    """Add a timestamped line to the report and print it."""
    prefix = {"INFO": "[INFO]", "OK": "[ OK ]", "WARN": "[WARN]", "ERROR": "[ERR!]"}.get(level, "[INFO]")
    line = f"{prefix}  {message}"
    REPORT_LINES.append(line)
    print(line)


def save_report():
    """Save the accumulated report to a text file."""
    if not LOG_OUTPUT_PATH:
        return
    try:
        os.makedirs(os.path.dirname(LOG_OUTPUT_PATH), exist_ok=True)
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        header = [
            "=" * 70,
            f"  DRG FBX EXPORT REPORT",
            f"  Generated: {timestamp}",
            f"  Scene: {cmds.file(query=True, sceneName=True, shortName=True)}",
            "=" * 70,
            "",
        ]
        with open(LOG_OUTPUT_PATH, "w") as f:
            f.write("\n".join(header + REPORT_LINES))
        report(f"Log saved to: {LOG_OUTPUT_PATH}", "OK")
    except Exception as e:
        report(f"Failed to save log file: {e}", "WARN")


def print_report_header():
    """Print a clean header to the Script Editor."""
    separator = "=" * 60
    print(f"\n{separator}")
    print("  DRG ANIMATION FBX EXPORTER — Export Report")
    print(separator)


def print_report_footer(success):
    """Print the final status to the Script Editor."""
    separator = "=" * 60
    status = "✓  EXPORT SUCCESSFUL" if success else "✗  EXPORT FAILED — Review errors above"
    print(f"\n{separator}")
    print(f"  {status}")
    print(f"{separator}\n")


# =============================================================================
# STEP 1: HIERARCHY VALIDATION
# =============================================================================

def get_joint_hierarchy(root_joint):
    """
    Traverse the joint hierarchy from root_joint downward.
    Returns an ordered list of (joint_name, parent_name) tuples.
    """
    hierarchy = []

    def traverse(joint, parent=""):
        # Strip namespace for comparison stability
        short_name = joint.split("|")[-1].split(":")[-1]
        parent_short = parent.split("|")[-1].split(":")[-1] if parent else ""
        hierarchy.append((short_name, parent_short))
        children = cmds.listRelatives(joint, children=True, type="joint", fullPath=True) or []
        for child in sorted(children):  # Sort for deterministic order
            traverse(child, joint)

    traverse(root_joint)
    return hierarchy


def hierarchy_to_hash(hierarchy):
    """Generate a hash string from a hierarchy list for quick comparison."""
    hierarchy_str = json.dumps(hierarchy, separators=(",", ":"))
    return hashlib.md5(hierarchy_str.encode()).hexdigest()


def validate_hierarchy(root_joint):
    """
    Compare the current scene's joint hierarchy to the saved reference.
    Returns (is_valid, message) tuple.
    """
    report("— Hierarchy Validation —")

    if not cmds.objExists(root_joint):
        return False, f"Root joint '{root_joint}' does not exist in the scene."

    current_hierarchy = get_joint_hierarchy(root_joint)
    current_hash = hierarchy_to_hash(current_hierarchy)

    ref_path = HIERARCHY_REFERENCE_PATH

    # No reference file exists — this is the first export, save the reference
    if not os.path.exists(ref_path):
        try:
            os.makedirs(os.path.dirname(ref_path), exist_ok=True)
            ref_data = {
                "hash": current_hash,
                "joint_count": len(current_hierarchy),
                "hierarchy": current_hierarchy,
                "created_from": cmds.file(query=True, sceneName=True),
                "created_at": datetime.datetime.now().isoformat(),
            }
            with open(ref_path, "w") as f:
                json.dump(ref_data, f, indent=2)
            report(f"No reference found. Saved new hierarchy reference: {ref_path}", "OK")
            report(f"Joint count: {len(current_hierarchy)}", "INFO")
            return True, "Reference created. First export — no comparison performed."
        except Exception as e:
            return False, f"Failed to save hierarchy reference: {e}"

    # Reference exists — compare
    try:
        with open(ref_path, "r") as f:
            ref_data = json.load(f)
    except Exception as e:
        return False, f"Failed to load hierarchy reference: {e}"

    ref_hierarchy = ref_data.get("hierarchy", [])
    ref_hash = ref_data.get("hash", "")
    ref_count = ref_data.get("joint_count", 0)

    report(f"Reference joint count : {ref_count}", "INFO")
    report(f"Current joint count   : {len(current_hierarchy)}", "INFO")

    if current_hash == ref_hash:
        report("Hierarchy matches reference exactly. ✓", "OK")
        return True, "Hierarchy matches reference perfectly."

    # Hashes differ — find specific mismatches
    ref_set = {name for name, _ in ref_hierarchy}
    cur_set = {name for name, _ in current_hierarchy}

    missing_joints = ref_set - cur_set
    extra_joints = cur_set - ref_set

    mismatch_details = []
    if missing_joints:
        mismatch_details.append(f"MISSING joints (in reference, not in scene): {sorted(missing_joints)}")
        report(f"Missing joints: {sorted(missing_joints)}", "ERROR")
    if extra_joints:
        mismatch_details.append(f"EXTRA joints (in scene, not in reference): {sorted(extra_joints)}")
        report(f"Extra joints: {sorted(extra_joints)}", "ERROR")

    # Check ordering even if sets match
    if not missing_joints and not extra_joints:
        ref_order = [name for name, _ in ref_hierarchy]
        cur_order = [name for name, _ in current_hierarchy]
        order_diffs = [(i, r, c) for i, (r, c) in enumerate(zip(ref_order, cur_order)) if r != c]
        if order_diffs:
            mismatch_details.append(f"ORDERING MISMATCH at {len(order_diffs)} positions.")
            report(f"Joint ordering mismatch at {len(order_diffs)} positions.", "ERROR")

    if mismatch_details:
        return False, "HIERARCHY MISMATCH: " + " | ".join(mismatch_details)

    # Same joints, different hash — parent relationships differ
    return False, "HIERARCHY MISMATCH: Joints match but parent relationships differ."


# =============================================================================
# STEP 2: BAKE SIMULATION
# =============================================================================

def bake_joints(joint_list):
    """
    Bake simulation on all joints across the active playback range.
    Returns True on success, False on failure.
    """
    report("— Bake Simulation —")

    start_frame = int(cmds.playbackOptions(query=True, minTime=True))
    end_frame = int(cmds.playbackOptions(query=True, maxTime=True))
    report(f"Bake range: frames {start_frame} → {end_frame} ({end_frame - start_frame + 1} frames)", "INFO")

    if not joint_list:
        return False, "No joints provided for baking."

    try:
        cmds.select(joint_list, replace=True)
        cmds.bakeSimulation(
            joint_list,
            time=(start_frame, end_frame),
            sampleBy=1,
            attribute=["translateX", "translateY", "translateZ",
                       "rotateX", "rotateY", "rotateZ",
                       "scaleX", "scaleY", "scaleZ"],
            simulation=True,
            minimizeRotation=True,
            preserveOutsideKeys=False,
            sparseAnimCurveBake=False,
            removeBakedAttributeFromLayer=False,
            bakeOnOverrideLayer=False,
            controlPoints=False,
            shape=False,
        )
        report(f"Bake complete on {len(joint_list)} joints.", "OK")
        return True, f"Baked {len(joint_list)} joints over {end_frame - start_frame + 1} frames."
    except Exception as e:
        return False, f"Bake simulation failed: {e}"


# =============================================================================
# STEP 3: RIG CLEANING
# =============================================================================

def delete_nodes_of_types(node_types, label):
    """
    Delete all nodes matching the given types from the scene.
    Returns the count of deleted nodes.
    """
    deleted_count = 0
    for node_type in node_types:
        nodes = cmds.ls(type=node_type) or []
        if nodes:
            try:
                cmds.delete(nodes)
                deleted_count += len(nodes)
                report(f"  Deleted {len(nodes):>3} × {node_type}", "INFO")
            except Exception as e:
                report(f"  Warning: Could not delete some {node_type} nodes: {e}", "WARN")
    return deleted_count


def clean_rig():
    """
    Remove all constraints, IK handles, pair blends, and nurbs curves.
    Returns (success, message).
    """
    report("— Rig Cleaning —")
    total_deleted = 0

    try:
        # Delete constraints first
        report("Removing constraints:", "INFO")
        total_deleted += delete_nodes_of_types(CONSTRAINT_TYPES, "constraints")

        # Delete other rig nodes
        report("Removing rig utility nodes:", "INFO")
        total_deleted += delete_nodes_of_types(CLEANUP_NODE_TYPES, "rig nodes")

        report(f"Rig clean complete. Total nodes removed: {total_deleted}", "OK")
        return True, f"Removed {total_deleted} rig nodes successfully."
    except Exception as e:
        return False, f"Rig cleaning encountered an error: {e}"


# =============================================================================
# STEP 4: FBX EXPORT
# =============================================================================

def configure_fbx_export_settings():
    """Apply Unity-friendly FBX export settings via MEL commands."""
    fmt = "ascii" if FBX_FORMAT.lower() == "ascii" else "binary"

    mel.eval("FBXResetExport")
    mel.eval(f'FBXExportFileVersion -v FBX202000')
    mel.eval(f'FBXExportInAscii -v {"true" if fmt == "ascii" else "false"}')

    # Animation
    mel.eval("FBXExportBakeComplexAnimation -v false")   # Already baked on joints
    mel.eval("FBXExportAnimationOnly -v false")
    mel.eval("FBXExportUseSceneName -v false")

    # Clean: no constraints, cameras, lights, embed media
    mel.eval("FBXExportConstraints -v false")
    mel.eval("FBXExportCameras -v false")
    mel.eval("FBXExportLights -v false")
    mel.eval("FBXExportEmbeddedTextures -v false")
    mel.eval("FBXExportInputConnections -v false")

    # Geometry
    mel.eval("FBXExportSmoothingGroups -v true")
    mel.eval("FBXExportHardEdges -v false")
    mel.eval("FBXExportTangents -v false")
    mel.eval("FBXExportInstances -v false")

    # Units and Axis (Unity uses Y-up)
    mel.eval("FBXExportUpAxis y")
    mel.eval("FBXExportScaleFactor 1.0")


def export_fbx(selection, output_path):
    """
    Export the given selection to FBX at output_path.
    Returns (success, message).
    """
    report("— FBX Export —")
    report(f"Output path: {output_path}", "INFO")

    try:
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
    except Exception as e:
        return False, f"Could not create output directory: {e}"

    try:
        cmds.select(selection, replace=True)
        configure_fbx_export_settings()

        # Export using MEL FBX command (most reliable method)
        safe_path = output_path.replace("\\", "/")
        mel.eval(f'FBXExport -f "{safe_path}" -s')

        if os.path.exists(output_path):
            size_kb = os.path.getsize(output_path) / 1024
            report(f"FBX exported successfully. File size: {size_kb:.1f} KB", "OK")
            return True, output_path
        else:
            return False, "Export command ran but output file not found on disk."
    except Exception as e:
        return False, f"FBX export failed: {e}\n{traceback.format_exc()}"


# =============================================================================
# MAIN EXPORT PIPELINE
# =============================================================================

def run_export_pipeline(root_joint, mesh_nodes=None):
    """
    Main pipeline: validate → bake → clean → export → undo.
    This is the core function called by the UI.
    """
    global REPORT_LINES
    REPORT_LINES = []

    print_report_header()
    report(f"Root Joint : {root_joint}", "INFO")
    report(f"Meshes     : {mesh_nodes or 'None specified'}", "INFO")
    report(f"Output Dir : {OUTPUT_DIR}", "INFO")

    overall_success = True

    # ──────────────────────────────────────────────────
    # STEP 1: Hierarchy Validation
    # ──────────────────────────────────────────────────
    is_valid, hierarchy_message = validate_hierarchy(root_joint)
    report(f"Hierarchy result: {hierarchy_message}", "OK" if is_valid else "ERROR")

    if not is_valid:
        report("Aborting export due to hierarchy mismatch.", "ERROR")
        report("Fix the hierarchy issues before exporting this scene.", "ERROR")
        print_report_footer(False)
        save_report()
        cmds.warning("DRG Exporter: Hierarchy mismatch detected. Export aborted. Check Script Editor.")
        return False

    # ──────────────────────────────────────────────────
    # STEP 2: Collect joint list
    # ──────────────────────────────────────────────────
    all_joints = cmds.listRelatives(root_joint, allDescendents=True, type="joint", fullPath=True) or []
    all_joints = [root_joint] + all_joints
    report(f"Total joints to process: {len(all_joints)}", "INFO")

    # ──────────────────────────────────────────────────
    # STEP 3: Open Undo Chunk (non-destructive workflow)
    # ──────────────────────────────────────────────────
    if AUTO_UNDO_AFTER_EXPORT:
        report("Opening undo chunk — scene will be restored after export.", "INFO")
        cmds.undoInfo(openChunk=True, chunkName="DRG_FBX_Export")

    try:
        # ──────────────────────────────────────────────
        # STEP 4: Bake Simulation
        # ──────────────────────────────────────────────
        bake_success, bake_message = bake_joints(all_joints)
        report(f"Bake result: {bake_message}", "OK" if bake_success else "ERROR")
        if not bake_success:
            overall_success = False
            raise RuntimeError(f"Bake failed: {bake_message}")

        # ──────────────────────────────────────────────
        # STEP 5: Clean Rig
        # ──────────────────────────────────────────────
        clean_success, clean_message = clean_rig()
        report(f"Clean result: {clean_message}", "OK" if clean_success else "WARN")
        if not clean_success:
            overall_success = False  # Non-fatal, still attempt export

        # ──────────────────────────────────────────────
        # STEP 6: FBX Export
        # ──────────────────────────────────────────────
        scene_name = cmds.file(query=True, sceneName=True, shortName=True)
        scene_base = os.path.splitext(scene_name)[0] if scene_name else "animation"
        fbx_filename = f"{scene_base}{FBX_SUFFIX}.fbx"
        fbx_output_path = os.path.join(OUTPUT_DIR, fbx_filename).replace("\\", "/")

        # Build selection: root joint + optional meshes
        export_selection = [root_joint]
        if mesh_nodes:
            valid_meshes = [m for m in mesh_nodes if cmds.objExists(m)]
            export_selection.extend(valid_meshes)
            if len(valid_meshes) < len(mesh_nodes):
                missing = [m for m in mesh_nodes if not cmds.objExists(m)]
                report(f"Meshes not found in scene (skipped): {missing}", "WARN")

        export_success, export_message = export_fbx(export_selection, fbx_output_path)
        report(f"Export result: {export_message}", "OK" if export_success else "ERROR")
        if not export_success:
            overall_success = False

    except Exception as e:
        overall_success = False
        report(f"Pipeline error: {e}", "ERROR")
        report(traceback.format_exc(), "ERROR")

    finally:
        # ──────────────────────────────────────────────
        # STEP 7: Undo destructive operations
        # ──────────────────────────────────────────────
        if AUTO_UNDO_AFTER_EXPORT:
            cmds.undoInfo(closeChunk=True)
            cmds.undo()
            report("Scene restored to pre-export state via undo. ✓", "OK")

    # ──────────────────────────────────────────────────
    # Final report
    # ──────────────────────────────────────────────────
    print_report_footer(overall_success)
    save_report()

    if overall_success:
        cmds.inViewMessage(
            amg=f"<hl>DRG Export OK</hl> → {os.path.basename(fbx_output_path)}",
            pos="midCenter", fade=True, fadeStayTime=2000
        )
    else:
        cmds.warning("DRG Exporter: Export completed with errors. Check Script Editor for details.")

    return overall_success


# =============================================================================
# SIMPLE UI WINDOW
# =============================================================================

def get_selection_field_value(field):
    """Helper to get text from a text field widget."""
    return cmds.textField(field, query=True, text=True).strip()


def build_ui():
    """Build a simple Maya UI window for the exporter."""
    window_name = "DRG_FBX_Exporter_Win"
    if cmds.window(window_name, exists=True):
        cmds.deleteUI(window_name)

    window = cmds.window(
        window_name,
        title="DRG — FBX Animation Exporter",
        widthHeight=(480, 340),
        resizeToFitChildren=True,
        sizeable=False,
    )

    cmds.columnLayout(adjustableColumn=True, rowSpacing=6, columnOffset=["both", 10])
    cmds.separator(height=10, style="none")

    # Title
    cmds.text(label="DRG FBX Animation Exporter", font="boldLabelFont", height=22)
    cmds.text(label="Technical Artist Pipeline Tool  |  Maya 2020+", font="smallPlainLabelFont")
    cmds.separator(height=12, style="in")

    # Root Joint field
    cmds.text(label="Root Joint:", align="left")
    cmds.rowLayout(numberOfColumns=2, columnWidth2=[350, 110], adjustableColumn=1)
    root_field = cmds.textField(placeholderText="e.g.  Root_Joint")
    cmds.button(
        label="← Get Selection",
        command=lambda _: cmds.textField(
            root_field, edit=True,
            text=(cmds.ls(selection=True, type="joint") or [""])[0]
        )
    )
    cmds.setParent("..")

    # Mesh nodes field
    cmds.separator(height=6, style="none")
    cmds.text(label="Mesh node(s) to include (optional, comma-separated):", align="left")
    cmds.rowLayout(numberOfColumns=2, columnWidth2=[350, 110], adjustableColumn=1)
    mesh_field = cmds.textField(placeholderText="e.g.  Body_Mesh, Armor_Mesh")
    cmds.button(
        label="← Get Selection",
        command=lambda _: cmds.textField(
            mesh_field, edit=True,
            text=", ".join(cmds.ls(selection=True, type="mesh", long=True) or
                           cmds.ls(selection=True) or [])
        )
    )
    cmds.setParent("..")

    # Output dir field
    cmds.separator(height=6, style="none")
    cmds.text(label="Output Directory:", align="left")
    out_field = cmds.textField(text=OUTPUT_DIR)

    # Undo checkbox
    cmds.separator(height=8, style="none")
    undo_check = cmds.checkBox(
        label="Restore scene after export (recommended — non-destructive mode)",
        value=AUTO_UNDO_AFTER_EXPORT
    )

    # Buttons
    cmds.separator(height=10, style="in")
    cmds.rowLayout(numberOfColumns=2, columnWidth2=[235, 235], adjustableColumn=True)

    def on_validate(_):
        root = get_selection_field_value(root_field)
        if not root:
            cmds.warning("Please enter a Root Joint name.")
            return
        valid, msg = validate_hierarchy(root)
        result_label = "✓  Hierarchy OK" if valid else "✗  Mismatch — see Script Editor"
        cmds.confirmDialog(title="Hierarchy Check", message=f"{result_label}\n\n{msg}", button=["OK"])

    def on_export(_):
        global OUTPUT_DIR, AUTO_UNDO_AFTER_EXPORT
        root = get_selection_field_value(root_field)
        if not root:
            cmds.warning("Please enter or select a Root Joint.")
            return
        OUTPUT_DIR = get_selection_field_value(out_field) or OUTPUT_DIR
        AUTO_UNDO_AFTER_EXPORT = cmds.checkBox(undo_check, query=True, value=True)

        mesh_text = get_selection_field_value(mesh_field)
        meshes = [m.strip() for m in mesh_text.split(",") if m.strip()] if mesh_text else None

        run_export_pipeline(root, meshes)

    cmds.button(label="✔  Validate Hierarchy Only", command=on_validate, height=36)
    cmds.button(label="▶  RUN FULL EXPORT", command=on_export, height=36,
                backgroundColor=[0.2, 0.5, 0.2])
    cmds.setParent("..")

    cmds.separator(height=10, style="none")
    cmds.setParent("..")

    cmds.showWindow(window)


# =============================================================================
# ENTRY POINT — Run this script to open the UI
# =============================================================================
build_ui()
