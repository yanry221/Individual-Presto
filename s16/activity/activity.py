"""activity.py - IFC model loader and element inventory for Blender + Bonsai.

Run this script from Blender's Scripting workspace with Bonsai installed.
It opens the IFC file, optionally loads it into the Bonsai project, and writes
CSV/TXT inventories beside the IFC file.
"""

from pathlib import Path
import csv
import json
import traceback

# ---------------------------------------------------------------------------
# USER SETTINGS
# ---------------------------------------------------------------------------
# Leave IFC_PATH empty to use the IFC file beside this script. If the script
# is run from Blender's Text Editor, SCRIPT_DIR is used as the fallback.
IFC_FILENAME = "AC20-FZK-Haus_renamed_Recolored.ifc"
IFC_PATH = ""  # Example: r"C:\\Projects\\AC20-FZK-Haus_renamed_Recolored.ifc"
TRY_LOAD_IN_BONSAI = True
EXPORT_PROPERTY_SETS = True

# IFC classes to include in the element inventory.
ELEMENT_CLASSES = [
    "IfcWall", "IfcWallStandardCase", "IfcSlab", "IfcDoor", "IfcWindow",
    "IfcColumn", "IfcBeam", "IfcRoof", "IfcStair", "IfcStairFlight",
    "IfcRailing", "IfcCurtainWall", "IfcFooting", "IfcPile",
    "IfcBuildingElementProxy", "IfcFurnishingElement", "IfcFlowTerminal",
    "IfcFlowSegment", "IfcFlowFitting", "IfcSpace", "IfcPlate", "IfcMember",
]


def get_script_directory():
    try:
        return Path(__file__).resolve().parent
    except NameError:
        # Blender Text Editor fallback: use the saved .blend directory.
        try:
            import bpy
            if bpy.data.filepath:
                return Path(bpy.data.filepath).resolve().parent
        except Exception:
            pass
        return Path.cwd()


def resolve_ifc_path():
    if IFC_PATH.strip():
        candidate = Path(IFC_PATH).expanduser()
    else:
        candidate = get_script_directory() / IFC_FILENAME
    if not candidate.is_file():
        raise FileNotFoundError(
            "IFC file not found: {}\nSet IFC_PATH at the top of activity.py "
            "or place the IFC file beside this script.".format(candidate)
        )
    return candidate.resolve()


def safe_attr(entity, name, default=""):
    try:
        value = getattr(entity, name, None)
        return default if value is None else value
    except Exception:
        return default


def get_storey(element):
    try:
        for rel in getattr(element, "ContainedInStructure", []) or []:
            structure = getattr(rel, "RelatingStructure", None)
            if structure and structure.is_a("IfcBuildingStorey"):
                return safe_attr(structure, "Name") or safe_attr(structure, "LongName")
    except Exception:
        pass
    return ""


def get_type_name(element, ifc):
    try:
        for rel in getattr(element, "IsTypedBy", []) or []:
            type_obj = getattr(rel, "RelatingType", None)
            if type_obj:
                return safe_attr(type_obj, "Name") or type_obj.is_a()
        # IFC2x3 compatibility
        for rel in getattr(element, "IsDefinedBy", []) or []:
            type_obj = getattr(rel, "RelatingType", None)
            if type_obj:
                return safe_attr(type_obj, "Name") or type_obj.is_a()
    except Exception:
        pass
    return ""


def get_psets(element):
    if not EXPORT_PROPERTY_SETS:
        return {}
    try:
        from ifcopenshell.util.element import get_psets as util_get_psets
        return util_get_psets(element, should_inherit=True)
    except Exception:
        return {}


def get_quantity_data(element):
    """Collect available IFC quantity sets without assuming every item has them."""
    result = {}
    for rel in getattr(element, "IsDefinedBy", []) or []:
        definition = getattr(rel, "RelatingPropertyDefinition", None)
        if not definition or not definition.is_a("IfcElementQuantity"):
            continue
        qset_name = safe_attr(definition, "Name") or "Quantities"
        values = {}
        for quantity in getattr(definition, "Quantities", []) or []:
            qname = safe_attr(quantity, "Name") or quantity.is_a()
            for attr in ("LengthValue", "AreaValue", "VolumeValue", "CountValue", "WeightValue", "TimeValue"):
                value = safe_attr(quantity, attr, None)
                if value is not None:
                    values[qname] = value
                    break
        result[qset_name] = values
    return result


def inventory_ifc(ifc, output_dir):
    counts = {}
    rows = []

    for class_name in ELEMENT_CLASSES:
        try:
            entities = ifc.by_type(class_name)
        except Exception:
            entities = []
        if entities:
            counts[class_name] = len(entities)
        for element in entities:
            # Avoid duplicate rows for inheritance-related classes.
            global_id = safe_attr(element, "GlobalId")
            row = {
                "GlobalId": global_id,
                "IFC_Class": element.is_a(),
                "Name": safe_attr(element, "Name"),
                "Description": safe_attr(element, "Description"),
                "ObjectType": safe_attr(element, "ObjectType"),
                "PredefinedType": safe_attr(element, "PredefinedType"),
                "Tag": safe_attr(element, "Tag"),
                "Type_Name": get_type_name(element, ifc),
                "Building_Storey": get_storey(element),
                "Property_Sets_JSON": json.dumps(get_psets(element), ensure_ascii=False, default=str),
                "Quantities_JSON": json.dumps(get_quantity_data(element), ensure_ascii=False, default=str),
            }
            rows.append(row)

    # De-duplicate inherited class results by GlobalId (or IFC entity id).
    unique = {}
    for row in rows:
        key = row["GlobalId"] or (row["IFC_Class"], row["Name"])
        unique[key] = row
    rows = list(unique.values())
    rows.sort(key=lambda r: (r["IFC_Class"], r["Building_Storey"], r["Name"]))

    csv_path = output_dir / "ifc_element_inventory.csv"
    fields = [
        "GlobalId", "IFC_Class", "Name", "Description", "ObjectType",
        "PredefinedType", "Tag", "Type_Name", "Building_Storey",
        "Property_Sets_JSON", "Quantities_JSON",
    ]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    report_path = output_dir / "ifc_model_report.txt"
    schema = "Unknown"
    try:
        schema = ", ".join(ifc.schema_identifiers)
    except Exception:
        schema = getattr(ifc, "schema", "Unknown")

    total = len(rows)
    with report_path.open("w", encoding="utf-8") as handle:
        handle.write("IFC MODEL ACTIVITY REPORT\n")
        handle.write("=" * 40 + "\n")
        handle.write("Model schema: {}\n".format(schema))
        handle.write("Unique inventoried elements: {}\n\n".format(total))
        handle.write("ELEMENT COUNTS BY IFC CLASS\n")
        handle.write("-" * 40 + "\n")
        for class_name, count in sorted(counts.items()):
            handle.write("{:<32} {:>8}\n".format(class_name, count))
        handle.write("\nCSV inventory: {}\n".format(csv_path.name))

    return csv_path, report_path, counts, total


def try_load_bonsai(ifc_path):
    if not TRY_LOAD_IN_BONSAI:
        return False, "Bonsai auto-load disabled in script settings."
    try:
        import bpy
    except Exception:
        return False, "Blender bpy module is unavailable; run this script inside Blender."

    # Bonsai operator availability differs slightly by release.
    try:
        operator = getattr(getattr(bpy.ops, "bim", None), "load_project", None)
        if operator is None:
            return False, "Bonsai load_project operator not found. Open the IFC using Bonsai's Project > Open command."
        operator(filepath=str(ifc_path))
        return True, "IFC load command sent to Bonsai."
    except Exception as exc:
        return False, "Bonsai auto-load did not complete: {}. Use Bonsai's Project > Open command.".format(exc)


def main():
    print("\n[activity.py] Starting IFC model activity...")
    ifc_path = resolve_ifc_path()
    output_dir = ifc_path.parent

    try:
        import ifcopenshell
    except ImportError as exc:
        raise RuntimeError(
            "IfcOpenShell is not available in this Blender installation. "
            "Install/use Blender with Bonsai enabled, then run activity.py again."
        ) from exc

    print("Opening IFC: {}".format(ifc_path))
    ifc = ifcopenshell.open(str(ifc_path))
    csv_path, report_path, counts, total = inventory_ifc(ifc, output_dir)
    loaded, load_message = try_load_bonsai(ifc_path)

    print("\nIFC INVENTORY COMPLETE")
    print("Unique elements: {}".format(total))
    for class_name, count in sorted(counts.items()):
        print("  {}: {}".format(class_name, count))
    print("CSV: {}".format(csv_path))
    print("Report: {}".format(report_path))
    print(load_message)
    print("[activity.py] Finished.\n")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("\n[activity.py] ERROR: {}".format(error))
        traceback.print_exc()
        raise
