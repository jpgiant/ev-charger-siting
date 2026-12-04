"""Build the styled QGIS project and borough atlas from results.map_* tables.

Run from the QGIS Python Console (Show Editor > Open > Run) after `evsite maps`.
Needs a PostgreSQL connection named "evsite" in the QGIS Browser, with credentials saved
or an auth config. Writes qgis/london_ev_access.qgz and data/out/atlas_boroughs.pdf.
Headless use: set EVSITE_QGIS_URI to a PostgreSQL connection string and run with
the Python that ships with QGIS.
"""

from __future__ import annotations

import os
import re
import zipfile
from pathlib import Path

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCategorizedSymbolRenderer,
    QgsCoordinateReferenceSystem,
    QgsDataSourceUri,
    QgsFillSymbol,
    QgsLayoutExporter,
    QgsLayoutFrame,
    QgsLayoutItemAttributeTable,
    QgsLayoutItemLabel,
    QgsLayoutItemLegend,
    QgsLayoutItemMap,
    QgsLayoutItemPage,
    QgsLayoutItemPicture,
    QgsLayoutItemScaleBar,
    QgsLayoutPoint,
    QgsLayoutSize,
    QgsLayoutTableColumn,
    QgsLegendStyle,
    QgsMarkerSymbol,
    QgsPalLayerSettings,
    QgsPrintLayout,
    QgsProject,
    QgsProperty,
    QgsProviderRegistry,
    QgsRendererCategory,
    QgsRuleBasedRenderer,
    QgsScaleBarSettings,
    QgsSymbolLayer,
    QgsTextFormat,
    QgsUnitTypes,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtCore import QRectF
from qgis.PyQt.QtGui import QColor, QFont

CONNECTION = "evsite"
TITLE = "London EV charger access"
CRS = "EPSG:27700"

try:
    ROOT = Path(__file__).resolve().parents[1]
except NameError:  # console editor without __file__
    ROOT = Path(r"D:\Freelance\EV Charger Siting")
PROJECT_PATH = ROOT / "qgis" / "london_ev_access.qgz"
ATLAS_PATH = ROOT / "data" / "out" / "atlas_boroughs.pdf"
BOROUGH_PDF_DIR = ROOT / "data" / "out" / "boroughs"  # borough_<code>.pdf, one page each

# walk time classes, green ramp matching the website: dark = close, light = far
WALK = [
    ("1 up to 3 min", "Up to 3 min", "#0b6e4f"),
    ("2 3 to 5 min", "3 to 5 min", "#3fa274"),
    ("3 5 to 10 min", "5 to 10 min", "#a8d8b9"),
    ("4 over 10 min", "Over 10 min", "#eef4f0"),
]
NEW = "#1f5bff"
INK = "#0f1f17"
MUTED = "#566a5e"

CREDITS = (
    "Contains OS data © Crown copyright and database right 2026; ONS Census 2021 and boundaries "
    "(OGL v3); DfT vehicle licensing statistics (OGL v3); © OpenStreetMap contributors (ODbL); "
    "Open Charge Map (CC BY 4.0)."
)


# classes searched by enum()
ENUM_ROOTS = {
    c.__name__: c
    for c in (
        Qgis,
        QgsLayoutExporter,
        QgsLayoutItemAttributeTable,
        QgsLayoutItemMap,
        QgsLayoutItemPage,
        QgsLegendStyle,
        QgsPalLayerSettings,
        QgsScaleBarSettings,
        QgsSymbolLayer,
        QgsUnitTypes,
    )
}


def enum(*paths: str):
    """First enum member that resolves; scoped names (QGIS 3.40+) before older aliases."""
    for path in paths:
        try:
            head, *rest = path.split(".")
            obj = ENUM_ROOTS[head]
            for part in rest:
                obj = getattr(obj, part)
            return obj
        except (KeyError, AttributeError):
            continue
    raise AttributeError(f"none of {paths} found in this QGIS version")


def scrub_password(path: Path) -> None:
    """Drop stored passwords from the saved project; QGIS asks on open (or use an auth config)."""
    with zipfile.ZipFile(path) as z:
        items = [(i, z.read(i.filename)) for i in z.infolist()]
    pat = re.compile(rb"\s*password='(?:[^'\\]|\\.)*'")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in items:
            z.writestr(info, pat.sub(b"", data) if info.filename.endswith(".qgs") else data)


def base_uri() -> QgsDataSourceUri:
    """Connection details from EVSITE_QGIS_URI or the saved QGIS connection."""
    env = os.environ.get("EVSITE_QGIS_URI")
    if env:
        return QgsDataSourceUri(env)
    md = QgsProviderRegistry.instance().providerMetadata("postgres")
    conn = md.findConnection(CONNECTION)
    if conn is None:
        raise RuntimeError(f'no PostgreSQL connection named "{CONNECTION}" in the QGIS Browser')
    return QgsDataSourceUri(conn.uri())


def pg_layer(table: str, name: str, key: str, subset: str = "") -> QgsVectorLayer:
    uri = base_uri()
    uri.setDataSource("results", table, "geom", subset, key)
    uri.setSrid("27700")
    lyr = QgsVectorLayer(uri.uri(False), name, "postgres")
    if not lyr.isValid():
        raise RuntimeError(f"cannot load results.{table}; run `evsite maps` first")
    return lyr


def fill(color: str, outline: str = "transparent", width: float = 0.0) -> QgsFillSymbol:
    return QgsFillSymbol.createSimple(
        {
            "color": color,
            "outline_color": outline,
            "outline_width": str(width),
            "outline_style": "solid" if width else "no",
        }
    )


def text_format(size: float, color: str = INK, bold: bool = False) -> QgsTextFormat:
    f = QgsTextFormat()
    font = QFont("Arial")
    font.setBold(bold)
    f.setFont(font)
    f.setSize(size)
    f.setColor(QColor(color))
    return f


def style_oa(lyr: QgsVectorLayer) -> None:
    cats = [QgsRendererCategory(v, fill(c), label) for v, label, c in WALK]
    lyr.setRenderer(QgsCategorizedSymbolRenderer("walk_class", cats))


def style_new_cover(lyr: QgsVectorLayer) -> None:
    sym = fill(NEW, NEW, 0.15)
    sym.setOpacity(0.45)
    lyr.renderer().setSymbol(sym)


def style_chargers(lyr: QgsVectorLayer) -> None:
    root = QgsRuleBasedRenderer.Rule(None)
    for expr, label, size in (
        ("kind = 'ac'", "Existing AC site", "1.0"),
        ("kind = 'rapid'", "Existing rapid-only site", "1.4"),
    ):
        sym = QgsMarkerSymbol.createSimple(
            {
                "name": "circle",
                "color": INK,
                "outline_color": "white",
                "outline_width": "0.1",
                "size": size,
            }
        )
        root.appendChild(QgsRuleBasedRenderer.Rule(sym, 0, 0, expr, label))
    lyr.setRenderer(QgsRuleBasedRenderer(root))
    # too dense to read at whole-London scale
    lyr.setScaleBasedVisibility(True)
    lyr.setMinimumScale(150000)


def style_sites(lyr: QgsVectorLayer) -> None:
    sym = QgsMarkerSymbol.createSimple(
        {"name": "circle", "color": NEW, "outline_color": "white", "outline_width": "0.3"}
    )
    # area scales with households added
    sym.setDataDefinedSize(
        QgsProperty.fromExpression(
            'scale_linear(sqrt("added_demand"), 0, sqrt(maximum("added_demand")), 2, 6)'
        )
    )
    # sites outside the atlas borough drawn faint
    sym.symbolLayer(0).setDataDefinedProperty(
        enum("QgsSymbolLayer.Property.FillColor", "QgsSymbolLayer.PropertyFillColor"),
        QgsProperty.fromExpression(
            "if(@atlas_featureid is null or \"borough_code\" = attribute(@atlas_feature, 'code'), "
            "'31,91,255,255', '31,91,255,70')"
        ),
    )
    lyr.renderer().setSymbol(sym)
    lab = QgsPalLayerSettings()
    lab.fieldName = (
        'if(@atlas_feature is not null and "borough_code" = '
        "attribute(@atlas_feature, 'code'), \"rank_in_borough\", '')"
    )
    lab.isExpression = True
    fmt = text_format(6.5, "white", bold=True)
    lab.setFormat(fmt)
    lab.placement = enum("Qgis.LabelPlacement.OverPoint", "QgsPalLayerSettings.OverPoint")
    lyr.setLabeling(QgsVectorLayerSimpleLabeling(lab))
    lyr.setLabelsEnabled(True)


def style_boroughs(lyr: QgsVectorLayer) -> None:
    # fades boroughs other than the atlas page; outlines all
    sym = fill("255,255,255,0", "#8fa398", 0.25)
    sym.symbolLayer(0).setDataDefinedProperty(
        enum("QgsSymbolLayer.Property.FillColor", "QgsSymbolLayer.PropertyFillColor"),
        QgsProperty.fromExpression(
            "if(@atlas_featureid is null or @atlas_featureid = $id, "
            "'255,255,255,0', '255,255,255,190')"
        ),
    )
    lyr.renderer().setSymbol(sym)
    lab = QgsPalLayerSettings()
    lab.fieldName = "if(@atlas_featureid is null, \"name\", '')"
    lab.isExpression = True
    lab.setFormat(text_format(7, MUTED))
    lyr.setLabeling(QgsVectorLayerSimpleLabeling(lab))
    lyr.setLabelsEnabled(True)


def label(layout: QgsPrintLayout, text: str, x, y, w, h, size, color=INK, bold=False):
    item = QgsLayoutItemLabel(layout)
    item.setText(text)
    item.setTextFormat(text_format(size, color, bold))
    item.attemptMove(QgsLayoutPoint(x, y))
    item.attemptResize(QgsLayoutSize(w, h))
    layout.addLayoutItem(item)
    return item


def build_layout(project: QgsProject, boroughs, sites, legend_layers) -> QgsPrintLayout:
    layout = QgsPrintLayout(project)
    layout.initializeDefaults()  # one A4 page
    layout.setName("Borough atlas")
    layout.pageCollection().page(0).setPageSize(
        "A4", enum("QgsLayoutItemPage.Orientation.Landscape", "QgsLayoutItemPage.Landscape")
    )

    m = QgsLayoutItemMap(layout)
    m.attemptMove(QgsLayoutPoint(8, 8))
    m.attemptResize(QgsLayoutSize(185, 194))
    m.setCrs(QgsCoordinateReferenceSystem(CRS))
    m.setExtent(boroughs.extent())
    m.setFrameEnabled(True)
    m.setFrameStrokeColor(QColor("#dfe8e2"))
    m.setAtlasDriven(True)
    m.setAtlasScalingMode(enum("QgsLayoutItemMap.AtlasScalingMode.Auto", "QgsLayoutItemMap.Auto"))
    m.setAtlasMargin(0.06)
    layout.addLayoutItem(m)

    x0, w = 200, 89
    label(layout, "[% attribute(@atlas_feature, 'name') %]", x0, 8, w, 10, 16, bold=True)
    label(layout, f"{TITLE}: public AC chargers within a 5-minute walk", x0, 18, w, 6, 7.5, MUTED)
    label(
        layout,
        "No-driveway car households: [% format_number(attribute(@atlas_feature, 'demand'), 0) %]\n"
        "Within a 5-minute walk today: [% attribute(@atlas_feature, 'pct_before') %]%\n"
        "With the 100 London-wide sites: [% attribute(@atlas_feature, 'pct_after') %]% "
        "(+[% format_number(attribute(@atlas_feature, 'added'), 0) %])\n"
        "New sites in this borough: [% attribute(@atlas_feature, 'new_sites') %]   "
        "Existing AC sites: [% format_number(attribute(@atlas_feature, 'ac_sites'), 0) %]",
        x0,
        27,
        w,
        24,
        8.5,
    )

    table = QgsLayoutItemAttributeTable.create(layout)
    table.setVectorLayer(sites)
    cols = []
    for field, head, width in (
        ("rank_in_borough", "#", 8),
        ("name", "Site", 50),
        ("added_demand", "Households added", 26),
    ):
        c = QgsLayoutTableColumn(head)
        c.setAttribute(field)
        c.setWidth(width)
        cols.append(c)
    table.setColumns(cols)
    sort = QgsLayoutTableColumn()
    sort.setAttribute("rank_in_borough")
    table.setSortColumns([sort])
    table.setFilterFeatures(True)
    table.setFeatureFilter("\"borough_code\" = attribute(@atlas_feature, 'code')")
    table.setMaximumNumberOfFeatures(10)
    table.setHeaderTextFormat(text_format(7.5, INK, bold=True))
    table.setContentTextFormat(text_format(7.5))
    table.setGridStrokeWidth(0.1)
    table.setGridColor(QColor("#c5d3ca"))
    table.setEmptyTableBehavior(
        enum(
            "QgsLayoutItemAttributeTable.EmptyTableMode.ShowMessage",
            "QgsLayoutItemAttributeTable.ShowMessage",
        )
    )
    table.setEmptyTableMessage("No new sites chosen in this borough")
    layout.addMultiFrame(table)
    frame = QgsLayoutFrame(layout, table)
    frame.attemptSetSceneRect(QRectF(x0, 54, w, 62))
    table.addFrame(frame)

    leg = QgsLayoutItemLegend(layout)
    leg.setTitle("Map key")
    for st, size, bold in (
        (enum("QgsLegendStyle.Style.Title", "QgsLegendStyle.Title"), 9, True),
        (enum("QgsLegendStyle.Style.Subgroup", "QgsLegendStyle.Subgroup"), 7.5, True),
        (enum("QgsLegendStyle.Style.SymbolLabel", "QgsLegendStyle.SymbolLabel"), 7, False),
    ):
        leg.rstyle(st).setTextFormat(text_format(size, INK, bold))
    leg.setSymbolWidth(5)
    leg.setSymbolHeight(3)
    leg.setLinkedMap(m)
    leg.setAutoUpdateModel(False)
    root = leg.model().rootGroup()
    root.removeAllChildren()
    for lyr in legend_layers:
        root.addLayer(lyr)
    leg.attemptMove(QgsLayoutPoint(x0, 118))
    leg.setResizeToContents(True)
    layout.addLayoutItem(leg)

    bar = QgsLayoutItemScaleBar(layout)
    bar.setStyle("Single Box")
    bar.setLinkedMap(m)
    bar.setUnits(enum("Qgis.DistanceUnit.Kilometers", "QgsUnitTypes.DistanceKilometers"))
    bar.setUnitLabel("km")
    bar.setTextFormat(text_format(7))
    bar.setNumberOfSegments(2)
    bar.setNumberOfSegmentsLeft(0)
    bar.setUnitsPerSegment(0.5)
    bar.setSegmentSizeMode(
        enum("Qgis.ScaleBarSegmentSizeMode.FitWidth", "QgsScaleBarSettings.SegmentSizeFitWidth")
    )
    bar.setMinimumBarWidth(15)
    bar.setMaximumBarWidth(35)
    bar.attemptMove(QgsLayoutPoint(12, 190))
    layout.addLayoutItem(bar)

    arrow = QgsLayoutItemPicture(layout)
    arrow.setPicturePath(":/images/north_arrows/layout_default_north_arrow.svg")
    arrow.attemptMove(QgsLayoutPoint(182, 11))
    arrow.attemptResize(QgsLayoutSize(8, 10))
    layout.addLayoutItem(arrow)

    label(layout, CREDITS, x0, 190, w, 14, 5.5, MUTED)

    atlas = layout.atlas()
    atlas.setCoverageLayer(boroughs)
    atlas.setPageNameExpression('"name"')
    atlas.setSortFeatures(True)
    atlas.setSortExpression('"name"')
    atlas.setFilenameExpression("'borough_' || \"code\"")
    atlas.setEnabled(True)
    project.layoutManager().addLayout(layout)
    return layout


def build(export_pdf: bool = True) -> Path:
    project = QgsProject.instance()
    project.clear()
    project.setCrs(QgsCoordinateReferenceSystem(CRS))
    project.setTitle(TITLE)

    oa = pg_layer("map_oa", "Walk time to nearest charger", "oa21cd")
    new = pg_layer("map_oa", "Newly covered by new sites", "oa21cd", '"new_cover"')
    chargers = pg_layer("map_chargers", "Existing chargers", "id")
    sites = pg_layer("map_sites", "New sites (100, London-wide)", "rank")
    boroughs = pg_layer("map_borough", "Boroughs", "code")

    style_oa(oa)
    style_new_cover(new)
    style_chargers(chargers)
    style_sites(sites)
    style_boroughs(boroughs)

    # drawing order: last added is drawn first
    for lyr in (oa, new, boroughs, chargers, sites):
        project.addMapLayer(lyr, False)
    tree = project.layerTreeRoot()
    for lyr in (sites, chargers, boroughs, new, oa):
        tree.addLayer(lyr)

    layout = build_layout(project, boroughs, sites, [oa, new, chargers, sites])

    PROJECT_PATH.parent.mkdir(parents=True, exist_ok=True)
    project.write(str(PROJECT_PATH))
    scrub_password(PROJECT_PATH)
    if export_pdf:
        ATLAS_PATH.parent.mkdir(parents=True, exist_ok=True)
        settings = QgsLayoutExporter.PdfExportSettings()
        settings.dpi = 200
        res, err = QgsLayoutExporter.exportToPdf(layout.atlas(), str(ATLAS_PATH), settings)
        if res != enum("QgsLayoutExporter.ExportResult.Success", "QgsLayoutExporter.Success"):
            raise RuntimeError(f"atlas export failed: {err}")
        # single-page files for the website: far smaller than the full atlas
        BOROUGH_PDF_DIR.mkdir(parents=True, exist_ok=True)
        res, err = QgsLayoutExporter.exportToPdfs(
            layout.atlas(), str(BOROUGH_PDF_DIR / "borough.pdf"), settings
        )  # files go in the folder of this path, named by the atlas filename expression
        if res != enum("QgsLayoutExporter.ExportResult.Success", "QgsLayoutExporter.Success"):
            raise RuntimeError(f"borough PDF export failed: {err}")
    return PROJECT_PATH


def main() -> None:
    app = QgsApplication([], False)
    app.initQgis()
    try:
        print(build())
    finally:
        app.exitQgis()


if __name__ in ("__main__", "__console__"):
    if QgsApplication.instance() is None:
        main()
    else:
        print(f"saved {build()}; atlas at {ATLAS_PATH}")
