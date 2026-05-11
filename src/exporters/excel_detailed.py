"""
Feature-listing Excel exporter (template style).

This workbook is meant to match the "Feature Breakdown & Effort Estimation" template layout:
- Phase header rows (merged, dark green)
- Module / Feature cells merged vertically over their sub-task rows
- Sub-task rows with Complexity + FE/BE/AI/QA/PM + Notes

The source of truth is the existing analysis payload produced by the workflow.
We keep this exporter deterministic (no LLM calls).
"""

from __future__ import annotations

import re
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


def _clean_feature_title(value: Any) -> str:
    """
    Clean feature titles so they display nicely in Excel.
    - Strips list markers ("-", "*", bullets) and numbering ("1.", "1)")
    - Collapses whitespace/newlines
    - Keeps enough detail to be client-readable (without looking broken)
    """

    text = str(value or "").strip()
    if not text:
        return ""

    # Normalize bullets / list prefixes per line, preserve line breaks for Excel readability.
    parts: list[str] = []
    for raw_line in text.replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        # Strip common list/bullet prefixes safely (ASCII + unicode bullet via escape).
        line = line.lstrip("-*").lstrip("\u2022").strip()
        # Remove simple numeric prefixes like "1." or "1)"
        if len(line) >= 2 and line[0].isdigit() and line[1] in {".", ")"}:
            line = line[2:].strip()
        if line:
            parts.append(line)

    cleaned = "\n".join(parts) if parts else text
    # Collapse excessive whitespace within each line while keeping the line breaks.
    cleaned = "\n".join(" ".join(item.split()) for item in cleaned.split("\n"))

    # Strip templated prefixes so the sheet reads like a feature listing, not like requirements.
    # (Keep this conservative; we only remove very common boilerplate.)
    first_line = cleaned.split("\n", 1)[0].strip().lower()
    if first_line.startswith(("the system must ", "the platform must ", "the app must ")):
        cleaned = re.sub(r"^(the\s+(system|platform|app)\s+must)\s+", "", cleaned, flags=re.I).strip()
    if cleaned.lower().startswith(("support ", "provide ", "enable ", "allow ", "let ")):
        cleaned = re.sub(r"^(support|provide|enable|allow|let)\s+", "", cleaned, flags=re.I).strip()

    # If the string looks like "ERP/CRM - X: ..." keep the right side.
    if ":" in cleaned:
        left, right = cleaned.split(":", 1)
        left_key = left.strip().lower()
        if any(tok in left_key for tok in ("erp", "crm", "module", "phase")) or "-" in left_key:
            cleaned = right.strip() or cleaned

    # One more pass after ":" handling (common pattern: "<module>: Support <thing>").
    if cleaned.lower().startswith(("support ", "provide ", "enable ", "allow ", "let ")):
        cleaned = re.sub(r"^(support|provide|enable|allow|let)\s+", "", cleaned, flags=re.I).strip()

    # Final small normalization.
    cleaned = cleaned.strip().strip(".")
    if cleaned:
        cleaned = cleaned[:1].upper() + cleaned[1:]
    return cleaned


class DetailedExcelExporter:
    # Color scheme matching the screenshot (with small tweaks for readability).
    COLORS = {
        "title_bg": "1F4E78",  # Dark blue header
        "header_bg": "2F3E4E",  # Dark gray-blue column headers
        "phase_bg": "2F5233",  # Dark green phase rows
        "module_bg": "2D7D63",  # Green module column
        "feature_bg": "B7E1CD",  # Light green feature column
        "subtask_bg": "FFFFFF",  # Sub-task rows background
        "subtask_alt": "F7F9FB",  # Alternate row shading for readability
        "notes_highlight": "FFF2CC",  # Light yellow
        "white_text": "FFFFFF",
        "black_text": "000000",
        "grid": "D0D7DE",
    }

    def __init__(self, project_data: dict[str, Any]):
        self.project_data = project_data
        self.wb = Workbook()
        self.ws = self.wb.active
        self.ws.title = "Feature Breakdown & Estimation"
        self.current_row = 1

        self._thin_grid = Border(
            left=Side(style="thin", color=self.COLORS["grid"]),
            right=Side(style="thin", color=self.COLORS["grid"]),
            top=Side(style="thin", color=self.COLORS["grid"]),
            bottom=Side(style="thin", color=self.COLORS["grid"]),
        )
        self._thin_white = Border(
            left=Side(style="thin", color=self.COLORS["white_text"]),
            right=Side(style="thin", color=self.COLORS["white_text"]),
            top=Side(style="thin", color=self.COLORS["white_text"]),
            bottom=Side(style="thin", color=self.COLORS["white_text"]),
        )

    def generate_bytes(self) -> bytes:
        self._create_header()
        self._create_column_headers()
        self._populate_phases()
        self._apply_column_widths()
        self._finalize()
        buffer = BytesIO()
        self.wb.save(buffer)
        return buffer.getvalue()

    def _create_header(self) -> None:
        # Columns A-K
        self.ws.merge_cells("A1:K1")
        title_cell = self.ws["A1"]
        name = str(self.project_data.get("project_name") or "Project").strip() or "Project"
        # Keep ASCII to avoid encoding artifacts in some environments.
        title_cell.value = f"{name} - Web Platform Feature Breakdown & Effort Estimation"
        title_cell.font = Font(name="Calibri", size=14, bold=True, color=self.COLORS["white_text"])
        title_cell.fill = PatternFill(start_color=self.COLORS["title_bg"], end_color=self.COLORS["title_bg"], fill_type="solid")
        title_cell.alignment = Alignment(horizontal="center", vertical="center")
        self.ws.row_dimensions[1].height = 26

        self.ws.merge_cells("A2:K2")
        subtitle_cell = self.ws["A2"]
        subtitle_cell.value = "Fill in Complexity (Low/Medium/Hard) and effort in hours for each sub-task row."
        subtitle_cell.font = Font(name="Calibri", size=10, italic=True, color=self.COLORS["black_text"])
        subtitle_cell.fill = PatternFill(start_color=self.COLORS["subtask_bg"], end_color=self.COLORS["subtask_bg"], fill_type="solid")
        subtitle_cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        self.ws.row_dimensions[2].height = 30

        self.current_row = 3

    def _create_column_headers(self) -> None:
        headers = [
            "Phase",
            "Module",
            "Feature",
            "Sub-task / Description",
            "Complexity\n(Low/Medium/Hard)",
            "FE",
            "BE",
            "AI",
            "QA",
            "PM",
            "Notes / Assumptions",
        ]

        row = self.current_row
        for col_idx, header in enumerate(headers, start=1):
            cell = self.ws.cell(row=row, column=col_idx, value=header)
            cell.font = Font(name="Calibri", size=11, bold=True, color=self.COLORS["white_text"])
            cell.fill = PatternFill(start_color=self.COLORS["header_bg"], end_color=self.COLORS["header_bg"], fill_type="solid")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = self._thin_white
        self.ws.row_dimensions[row].height = 38
        self.current_row += 1

    def _populate_phases(self) -> None:
        for phase in self.project_data.get("phases", []) or []:
            self._add_phase_row(phase)
            phase_name = str(phase.get("name") or "").strip() or "PHASE 1 - MVP"
            for module in phase.get("modules", []) or []:
                self._add_module(module, phase_name=phase_name)

    def _add_phase_row(self, phase: dict[str, Any]) -> None:
        phase_name = str(phase.get("name") or "").strip() or "Phase"
        phase_text = phase_name
        description = str(phase.get("description") or "").strip()
        if description:
            phase_text = f"{phase_name}  |  {description}"

        row = self.current_row
        self.ws.merge_cells(f"A{row}:K{row}")
        cell = self.ws.cell(row=row, column=1, value=phase_text)
        cell.font = Font(name="Calibri", size=12, bold=True, color=self.COLORS["white_text"])
        cell.fill = PatternFill(start_color=self.COLORS["phase_bg"], end_color=self.COLORS["phase_bg"], fill_type="solid")
        cell.alignment = Alignment(horizontal="left", vertical="center")

        thick_bottom = Border(bottom=Side(style="thick", color=self.COLORS["black_text"]))
        for col in range(1, 12):
            self.ws.cell(row=row, column=col).border = thick_bottom

        self.ws.row_dimensions[row].height = 20
        self.current_row += 1

    def _add_module(self, module: dict[str, Any], *, phase_name: str) -> None:
        module_name = str(module.get("module_name") or module.get("name") or "").strip()
        if not module_name:
            module_name = "Core Platform"

        for feature in module.get("features", []) or []:
            self._add_feature(
                feature,
                phase_name=phase_name,
                module_name=module_name,
            )

    def _add_feature(self, feature: dict[str, Any], *, phase_name: str, module_name: str) -> None:
        feature_name = _clean_feature_title(feature.get("feature_name") or feature.get("feature") or "")
        if not feature_name:
            return

        subtasks = feature.get("subtasks", []) or []
        if not subtasks:
            return

        for index, subtask in enumerate(subtasks):
            self._add_subtask(
                subtask,
                phase_name=phase_name,
                module_name=module_name,
                feature_name=feature_name,
                feature_start=index == 0,
            )

    def _add_subtask(
        self,
        subtask: dict[str, Any],
        *,
        phase_name: str,
        module_name: str,
        feature_name: str,
        feature_start: bool,
    ) -> None:
        row = self.current_row
        alt_row = (row % 2) == 0

        description_text = str(subtask.get("description") or subtask.get("Sub-task / Description") or "")
        notes_text = str(subtask.get("notes") or "")

        def _cell(col: int, value: Any, *, align: Alignment) -> None:
            cell = self.ws.cell(row=row, column=col, value=value)
            cell.font = Font(name="Calibri", size=10, color=self.COLORS["black_text"])
            cell.alignment = align
            fill = self.COLORS["subtask_alt"] if alt_row else self.COLORS["subtask_bg"]
            cell.fill = PatternFill(start_color=fill, end_color=fill, fill_type="solid")
            cell.border = self._thin_grid

        # Phase / Module / Feature columns are repeated per row (no merged cells). This keeps the sheet filterable.
        phase_cell = self.ws.cell(row=row, column=1, value=phase_name)
        phase_cell.font = Font(name="Calibri", size=9, bold=True, color=self.COLORS["black_text"])
        phase_cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
        fill = self.COLORS["subtask_alt"] if alt_row else self.COLORS["subtask_bg"]
        phase_cell.fill = PatternFill(start_color=fill, end_color=fill, fill_type="solid")
        phase_cell.border = self._thin_grid

        module_cell = self.ws.cell(row=row, column=2, value=module_name)
        module_cell.font = Font(name="Calibri", size=10, bold=True, color=self.COLORS["white_text"])
        module_cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
        module_cell.fill = PatternFill(start_color=self.COLORS["module_bg"], end_color=self.COLORS["module_bg"], fill_type="solid")
        module_cell.border = self._thin_white

        feature_cell = self.ws.cell(row=row, column=3, value=feature_name)
        feature_cell.font = Font(name="Calibri", size=10, bold=True, color=self.COLORS["black_text"])
        feature_cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        feature_cell.fill = PatternFill(start_color=self.COLORS["feature_bg"], end_color=self.COLORS["feature_bg"], fill_type="solid")
        feature_cell.border = self._thin_grid

        _cell(4, description_text, align=Alignment(horizontal="left", vertical="top", wrap_text=True))
        _cell(5, str(subtask.get("complexity") or ""), align=Alignment(horizontal="center", vertical="center"))
        _cell(6, int(subtask.get("fe") or subtask.get("fe_hours") or 0), align=Alignment(horizontal="center", vertical="center"))
        _cell(7, int(subtask.get("be") or subtask.get("be_hours") or 0), align=Alignment(horizontal="center", vertical="center"))
        _cell(8, int(subtask.get("ai") or subtask.get("ai_hours") or 0), align=Alignment(horizontal="center", vertical="center"))
        _cell(9, int(subtask.get("qa") or 0), align=Alignment(horizontal="center", vertical="center"))
        _cell(10, int(subtask.get("pm") or 0), align=Alignment(horizontal="center", vertical="center"))

        notes_cell = self.ws.cell(row=row, column=11, value=notes_text)
        notes_cell.font = Font(name="Calibri", size=9, color=self.COLORS["black_text"])
        notes_cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        base_fill = self.COLORS["subtask_alt"] if alt_row else self.COLORS["subtask_bg"]
        notes_cell.fill = PatternFill(
            start_color=self.COLORS["notes_highlight"] if subtask.get("important_note") else base_fill,
            end_color=self.COLORS["notes_highlight"] if subtask.get("important_note") else base_fill,
            fill_type="solid",
        )
        notes_cell.border = self._thin_grid

        # Visual separator at the start of each feature block.
        if feature_start:
            top = Side(style="medium", color=self.COLORS["grid"])
            for col in range(1, 12):
                cell = self.ws.cell(row=row, column=col)
                # Preserve existing borders; only override the top edge.
                existing = cell.border or self._thin_grid
                cell.border = Border(
                    left=existing.left,
                    right=existing.right,
                    top=top,
                    bottom=existing.bottom,
                )

        # Make long descriptions visible by default by scaling row height based on text length.
        # (Excel's true auto-fit is not available via openpyxl reliably.)
        def _estimate_wrapped_lines(value: str, *, col_width: int) -> int:
            # openpyxl column widths are roughly "characters of Calibri 11".
            # Use a conservative chars-per-line so rows are taller and fully readable by default.
            chars_per_line = max(14, int(col_width * 0.9))
            total = 0
            for seg in str(value or "").replace("\r", "\n").split("\n"):
                seg = seg.strip()
                if not seg:
                    total += 1
                    continue
                total += max(1, int((len(seg) / chars_per_line) + 0.999))
            return max(1, total)

        estimated_lines = max(
            _estimate_wrapped_lines(feature_name, col_width=28),  # Column C
            _estimate_wrapped_lines(description_text, col_width=62),  # Column D
            _estimate_wrapped_lines(notes_text, col_width=42),  # Column K
        )
        # Bigger per-line height keeps everything visible without manual expansion.
        # Cap to prevent the sheet becoming unusable for extremely long text.
        self.ws.row_dimensions[row].height = min(260, max(30, 18 + (estimated_lines - 1) * 16))
        self.current_row += 1

    def _apply_column_widths(self) -> None:
        widths = {
            1: 16,  # Phase
            2: 24,  # Module
            3: 28,  # Feature
            4: 62,  # Sub-task
            5: 16,  # Complexity
            6: 7,  # FE
            7: 7,  # BE
            8: 7,  # AI
            9: 7,  # QA
            10: 7,  # PM
            11: 42,  # Notes
        }
        for col_idx, width in widths.items():
            self.ws.column_dimensions[get_column_letter(col_idx)].width = width

    def _finalize(self) -> None:
        # Freeze below the column header row (row 3 is title/notes; row 4 is headers)
        self.ws.freeze_panes = "A4"
        # Allow filtering/sorting in Excel.
        self.ws.auto_filter.ref = f"A3:K{max(3, self.current_row - 1)}"


def transform_editor_payload_to_template(project_name: str, editor_payload: dict[str, Any]) -> dict[str, Any]:
    phases = editor_payload.get("phases", []) or []
    modules = editor_payload.get("modules", []) or []
    modules_by_phase: dict[str, list[dict[str, Any]]] = {}
    for module in modules:
        phase = str(module.get("phase") or "").strip() or "PHASE 1 - MVP"
        modules_by_phase.setdefault(phase, []).append(module)

    formatted_phases: list[dict[str, Any]] = []
    for phase in phases:
        phase_name = str(phase.get("name") or "").strip()
        phase_modules = modules_by_phase.get(phase_name, [])
        formatted_modules: list[dict[str, Any]] = []
        for mod in phase_modules:
            formatted_features: list[dict[str, Any]] = []
            for feat in mod.get("features", []) or []:
                formatted_features.append(
                    {
                        "feature_name": feat.get("feature") or "",
                        "subtasks": [
                            {
                                "description": item.get("description", ""),
                                "complexity": item.get("complexity", ""),
                                "fe": int(item.get("fe") or 0),
                                "be": int(item.get("be") or 0),
                                "ai": int(item.get("ai") or 0),
                                "qa": int(item.get("qa") or 0),
                                "pm": int(item.get("pm") or 0),
                                "notes": item.get("notes") or "",
                            }
                            for item in (feat.get("subtasks", []) or [])
                            if isinstance(item, dict)
                        ],
                    }
                )
            formatted_modules.append(
                {
                    "module_name": mod.get("name") or "",
                    "features": formatted_features,
                }
            )

        formatted_phases.append(
            {
                "name": phase_name,
                "description": "",
                "modules": formatted_modules,
            }
        )

    if not formatted_phases and modules:
        # Fallback: all modules under a single phase.
        formatted_phases = [
            {
                "name": "PHASE 1 - MVP",
                "description": "",
                "modules": [
                    {
                        "module_name": mod.get("name") or "",
                        "features": [
                            {
                                "feature_name": feat.get("feature") or "",
                                "subtasks": feat.get("subtasks") or [],
                            }
                            for feat in (mod.get("features") or [])
                        ],
                    }
                    for mod in modules
                ],
            }
        ]

    return {"project_name": project_name, "phases": formatted_phases}


def build_feature_listing_workbook(analysis: dict[str, Any]) -> bytes:
    """
    Build a workbook matching the template-style feature listing.
    """
    # Editor payload gives us phase/module ordering, but the existing subtask generation is
    # intentionally generic. For the feature listing workbook we want feature-specific WBS rows.
    from ..generation.exporters.xlsx_estimate_exporter import MODULE_ROLE_SPLITS, build_estimation_editor_payload

    editor_payload = build_estimation_editor_payload(analysis)
    project_name = str(editor_payload.get("projectName") or "Project Estimate")
    if editor_payload.get("modules"):
        return DetailedExcelExporter(transform_editor_payload_to_template(project_name, editor_payload)).generate_bytes()

    module_estimates = analysis.get("moduleEstimates", []) or []
    feature_catalog = analysis.get("featureCatalog") or analysis.get("feature_catalog") or analysis.get("approved_feature_catalog") or []

    def _norm_key(value: Any) -> str:
        return " ".join(str(value or "").strip().lower().split())

    def _infer_complexity(hours: int) -> str:
        if hours <= 8:
            return "Low"
        if hours <= 20:
            return "Medium"
        return "Hard"

    def _split_total(total: int, weights: dict[str, float]) -> dict[str, int]:
        cols = ["FE", "BE", "AI", "QA", "PM"]
        raw = {k: float(total) * float(weights.get(k, 0.0)) for k in cols}
        rounded = {k: int(round(v)) for k, v in raw.items()}
        diff = int(total) - sum(rounded.values())
        if diff != 0:
            for key in ("BE", "FE", "QA", "PM", "AI"):
                if key in rounded:
                    rounded[key] += diff
                    break
        return rounded

    def _looks_generic_task(text: str) -> bool:
        t = _norm_key(text)
        return any(
            phrase in t
            for phrase in (
                "implement backend apis",
                "build ui ux",
                "screens and flows",
                "business rules for",
            )
        )

    def _heuristic_tasks(module_name: str, feature_name: str) -> list[dict[str, str]]:
        text = f"{module_name} {feature_name}".lower()

        def pack(items: list[tuple[str, str]]) -> list[dict[str, str]]:
            return [{"description": desc, "layer": layer} for desc, layer in items if str(desc).strip()]

        if "contract" in text:
            return pack(
                [
                    ("Data model: Contracts (buyer/supplier, product, qty, rate/currency, terms, effective/expiry dates, attachments, status history, audit log)", "Database"),
                    ("Backend: Contract APIs (create/update/approve/terminate), validation (dates/currency/totals), status transitions + audit", "Backend"),
                    ("UI: Contract list/detail (search, filters, attachments), approval actions, and clear error/empty states", "Frontend"),
                    ("Notifications: Expiry alerts + renewal reminders (configurable lead time, escalation rules)", "Backend"),
                    ("QA: Test contract lifecycle, RBAC permissions, attachments, and edge cases (edits post-approval)", "QA"),
                ]
            )
        if "rate difference" in text or " rd" in text:
            return pack(
                [
                    ("Data model: Rate sheets + RD ledger (agreed vs actual, delta), adjustments, and audit trail", "Database"),
                    ("Backend: RD calculation rules, posting/adjustment APIs, reconciliation support, idempotent updates", "Backend"),
                    ("UI: RD tracker (filters, drill-down to source docs), exports (CSV/XLSX) with totals", "Frontend"),
                    ("Reporting: Outstanding RD summary dashboards + optimized drill-down queries", "Backend"),
                    ("QA: Validate calculations, rounding/adjustments, reconciliation scenarios, audit logging", "QA"),
                ]
            )
        if "dispatch" in text and "schedul" in text:
            return pack(
                [
                    ("Data model: Dispatch plans (orders, truck/container, dates), shipment milestones, capacity/availability constraints", "Database"),
                    ("Backend: Scheduling APIs (create/reschedule/cancel), conflict checks, status updates + audit trail", "Backend"),
                    ("UI: Dispatch board/calendar (assignment, status updates), conflict visibility and resolution flows", "Frontend"),
                    ("Notifications/Integrations: Notify stakeholders on schedule changes; optional hooks to warehouse/ERP", "Backend"),
                    ("QA: Test conflicts, reschedules, RBAC, and concurrency edge cases", "QA"),
                ]
            )
        if "proforma" in text or "invoice" in text:
            return pack(
                [
                    ("Data model: Proforma/Invoice (series, buyer, line items, taxes, currency/FX, payment terms), status history + audit", "Database"),
                    ("Backend: Number generation, PDF/Doc export, approvals, validation (totals/tax/currency), audit logging", "Backend"),
                    ("UI: Create/edit proforma with line items, preview/export, approval actions, strong validations", "Frontend"),
                    ("Integration: Send proformas via email/WhatsApp, track delivery, store correspondence links", "Backend"),
                    ("QA: Test uniqueness, edits post-approval, export correctness, and multi-currency math", "QA"),
                ]
            )
        if "document" in text or "checklist" in text:
            return pack(
                [
                    ("Storage model: Document types/tags, checklist items per workflow, version metadata, retention flags", "Database"),
                    ("Backend: Upload/download APIs with RBAC, file validation (size/type), checklist completion APIs, virus scan hook", "Backend"),
                    ("UI: Document upload/review with checklist status, version history, row-level error reporting", "Frontend"),
                    ("Compliance/Audit: retention rules, immutable audit log, export document register", "Backend"),
                    ("QA: Validate file types, permissions, missing-doc gating rules, audit entries", "QA"),
                ]
            )
        if "container" in text or "tracking" in text:
            return pack(
                [
                    ("Data model: Containers/Shipments, milestone definitions, tracking events, delays/holds with history", "Database"),
                    ("Backend: milestone update APIs (manual/auto), alerting/escalation rules, status calculations", "Backend"),
                    ("UI: Tracking timeline (milestones, docs, notes), filters by status/date, drill-down per record", "Frontend"),
                    ("Integration: carrier/3rd-party tracking ingestion hooks, retries + deduplication", "Backend"),
                    ("QA: Validate milestone ordering, SLA alerts, retries/dedup, audit logging", "QA"),
                ]
            )
        if "quotation" in text or "vendor" in text or "procurement" in text:
            return pack(
                [
                    ("Data model: Suppliers (300+), quotes, comparison matrices, selection decisions, rating history + audit", "Database"),
                    ("Backend: quote ingestion + comparison rules (price/terms/lead time), supplier rating APIs, approval workflow", "Backend"),
                    ("UI: side-by-side comparison (4-5 vendors), selection with justification, audit visibility", "Frontend"),
                    ("Reporting: supplier performance dashboards (win rate, quality) + exports", "Backend"),
                    ("QA: validate comparison math, permissions, approvals, and export/report filters", "QA"),
                ]
            )
        if "ticket" in text or "complaint" in text:
            return pack(
                [
                    ("Data model: tickets (buyer/supplier/internal), attachments/photos, assignees, SLA timers, escalation rules + audit", "Database"),
                    ("Backend: ticket workflow state machine + APIs, comments/timeline, audit trail, attachment handling", "Backend"),
                    ("UI: ticket inbox/queues, detail view timeline, attachment upload, escalation visibility", "Frontend"),
                    ("Notifications: SLA reminders + escalation alerts (email/WhatsApp) with anti-spam suppression", "Backend"),
                    ("QA: validate workflows, attachments, SLA timers, escalation timing under load", "QA"),
                ]
            )

        return pack(
            [
                (f"Data model: entities + audit trail for {feature_name}", "Database"),
                (f"Backend: APIs + validation + workflow for {feature_name}", "Backend"),
                (f"UI: screens + forms + search/filters for {feature_name}", "Frontend"),
                (f"QA: test cases + automation for {feature_name}", "QA"),
            ]
        )

    # Catalog index (module -> list of features).
    catalog_by_module: dict[str, list[dict[str, Any]]] = {}
    for item in feature_catalog or []:
        if not isinstance(item, dict):
            continue
        mod_key = _norm_key(item.get("module"))
        if mod_key:
            catalog_by_module.setdefault(mod_key, []).append(item)

    def _catalog_tasks(module_name: str, feature_name: str) -> list[dict[str, str]]:
        mod_key = _norm_key(module_name)
        feat_key = _norm_key(feature_name)
        if not feat_key:
            return []

        candidates = catalog_by_module.get(mod_key, [])
        if not candidates:
            candidates = [c for items in catalog_by_module.values() for c in items]

        def cand_key(cand: dict[str, Any]) -> str:
            name = cand.get("feature_name") or cand.get("featureName") or cand.get("feature") or ""
            name = _clean_feature_title(name)
            if ":" in name:
                name = name.split(":")[-1].strip()
            return _norm_key(name)

        best: dict[str, Any] | None = None
        best_score = 0
        for cand in candidates:
            key = cand_key(cand)
            if not key:
                continue
            score = 0
            if key == feat_key:
                score = 100
            elif key in feat_key or feat_key in key:
                score = 80
            else:
                score = len(set(key.split()) & set(feat_key.split()))
            if score > best_score:
                best_score = score
                best = cand

        if not best or best_score < 2:
            return []

        tasks_raw = best.get("technical_sub_tasks") or best.get("technicalSubTasks") or best.get("subtasks") or []
        out: list[dict[str, str]] = []
        for task in tasks_raw or []:
            if not isinstance(task, dict):
                continue
            desc = str(task.get("description") or "").strip()
            if not desc:
                continue
            layer = str(task.get("layer") or "Backend").strip() or "Backend"
            out.append({"description": _clean_feature_title(desc), "layer": layer})
        # If catalog tasks look generic or too low-detail, fall back to richer heuristics.
        def _low_detail(text: str) -> bool:
            t = str(text or "").strip()
            if not t:
                return True
            # If a task doesn't mention any concrete domain nouns, treat it as low-detail.
            # This helps us upgrade older catalog strings to richer heuristic WBS.
            signal_tokens = (
                "buyer",
                "supplier",
                "currency",
                "invoice",
                "audit",
                "approval",
                "status",
                "workflow",
                "idempot",
                "retry",
                "dedup",
                "attachment",
                "export",
                "sla",
                "series",
                "milestone",
                "checklist",
                "validation",
            )
            lowered = t.lower()
            has_signal = any(tok in lowered for tok in signal_tokens)
            if (len(t) < 110) and (not has_signal):
                return True
            return False

        if out and (all(_looks_generic_task(t["description"]) for t in out) or sum(1 for t in out if _low_detail(t["description"])) >= max(1, len(out) // 2)):
            return []
        return out[:8]

    LAYER_ROLE_WEIGHTS: dict[str, dict[str, float]] = {
        "Backend": {"BE": 1.0, "FE": 0.12, "AI": 0.15, "QA": 0.35, "PM": 0.2},
        "Frontend": {"FE": 1.0, "BE": 0.12, "AI": 0.05, "QA": 0.3, "PM": 0.2},
        "Database": {"BE": 0.9, "FE": 0.05, "AI": 0.1, "QA": 0.25, "PM": 0.15},
        "DevOps": {"BE": 0.7, "FE": 0.0, "AI": 0.05, "QA": 0.35, "PM": 0.2},
        "QA": {"QA": 1.0, "FE": 0.1, "BE": 0.1, "AI": 0.05, "PM": 0.2},
        "PM": {"PM": 1.0, "FE": 0.1, "BE": 0.1, "AI": 0.05, "QA": 0.1},
        "AI": {"AI": 1.0, "BE": 0.45, "FE": 0.08, "QA": 0.25, "PM": 0.2},
    }

    def _alloc_role_hours_across_tasks(role_hours: dict[str, int], tasks: list[dict[str, str]]) -> list[dict[str, int]]:
        roles = ["FE", "BE", "AI", "QA", "PM"]
        n = max(1, len(tasks))
        out = [{"FE": 0, "BE": 0, "AI": 0, "QA": 0, "PM": 0} for _ in range(n)]

        # Build weight vectors per role.
        weights: dict[str, list[float]] = {r: [0.0] * n for r in roles}
        for idx, task in enumerate(tasks):
            layer = str(task.get("layer") or "Backend").strip() or "Backend"
            layer = layer if layer in LAYER_ROLE_WEIGHTS else "Backend"
            for role in roles:
                weights[role][idx] = float(LAYER_ROLE_WEIGHTS[layer].get(role, 0.0))

        for role in roles:
            total = int(role_hours.get(role) or 0)
            if total <= 0:
                continue
            parts = weights.get(role) or [1.0] * n
            denom = sum(parts) or float(n)
            floats = [float(total) * (float(p) / denom) for p in parts]
            ints = [int(round(v)) for v in floats]
            diff = total - sum(ints)
            if diff:
                ints[-1] += diff
            for i in range(n):
                out[i][role] = ints[i]
        return out

    def _notes_for_layer(layer: str) -> str:
        return {
            "Database": "Confirm fields, constraints, and migration approach.",
            "Backend": "Confirm workflow rules, permissions, and failure cases.",
            "Frontend": "Confirm screens, validation, and empty/error states.",
            "DevOps": "Confirm environments, secrets, and monitoring needs.",
            "QA": "Confirm acceptance criteria and test coverage scope.",
            "AI": "Confirm inputs, evaluation, and human review fallback.",
            "PM": "Confirm scope boundaries and success criteria.",
        }.get((layer or "").strip(), "")

    # Module estimates lookup
    module_lookup: dict[str, dict[str, Any]] = {}
    module_lookup_norm: dict[str, str] = {}
    for item in module_estimates:
        if not isinstance(item, dict):
            continue
        name = str(item.get("module") or "").strip()
        if not name:
            continue
        module_lookup[name] = item
        module_lookup_norm[_norm_key(name)] = name

    formatted_phases: list[dict[str, Any]] = []
    editor_phases = editor_payload.get("phases", []) or []
    if not editor_phases:
        editor_phases = [{"name": "PHASE 1 - MVP", "modules": []}]

    for phase in editor_phases:
        phase_name = str(phase.get("name") or "").strip() or "PHASE 1 - MVP"
        phase_modules: list[dict[str, Any]] = []
        phase_module_names = phase.get("modules", []) or []
        if not phase_module_names:
            phase_module_names = list(module_lookup.keys())

        for module_name in phase_module_names:
            module_name = str(module_name or "").strip()
            if not module_name:
                continue
            resolved = module_lookup.get(module_name)
            if resolved is None:
                resolved = module_lookup.get(module_lookup_norm.get(_norm_key(module_name), ""), None)
            module_est = resolved or {}
            module_role_split = MODULE_ROLE_SPLITS.get(module_name, {"FE": 0.2, "BE": 0.55, "AI": 0.0, "QA": 0.15, "PM": 0.1})

            features_out: list[dict[str, Any]] = []
            for feat in module_est.get("featureEstimates", []) or []:
                if not isinstance(feat, dict):
                    continue
                feature_name = _clean_feature_title(feat.get("feature") or "")
                # Do not treat discovery clarifications / questions as features in the workbook.
                raw_feature_text = str(feat.get("feature") or "").strip()
                if "?: " in raw_feature_text or raw_feature_text.strip().endswith("?"):
                    continue
                if re.match(r"^(which|what|who|when|where|why|how)\b", raw_feature_text.strip(), flags=re.I):
                    continue
                total_hours = int(feat.get("hours") or 0)
                if not feature_name or total_hours <= 0:
                    continue

                tasks = _catalog_tasks(module_name, feature_name) or _heuristic_tasks(module_name, feature_name)
                role_hours = _split_total(total_hours, module_role_split)
                per_task_roles = _alloc_role_hours_across_tasks(role_hours, tasks)

                subtasks_out: list[dict[str, Any]] = []
                for idx, task in enumerate(tasks):
                    alloc = per_task_roles[idx]
                    task_total = int(sum(alloc.values()))
                    subtasks_out.append(
                        {
                            "description": task.get("description", ""),
                            "complexity": _infer_complexity(task_total),
                            "fe": alloc["FE"],
                            "be": alloc["BE"],
                            "ai": alloc["AI"],
                            "qa": alloc["QA"],
                            "pm": alloc["PM"],
                            "notes": _notes_for_layer(str(task.get("layer") or "")),
                        }
                    )

                features_out.append({"feature_name": feature_name, "subtasks": subtasks_out})

            if features_out:
                phase_modules.append({"module_name": module_name, "features": features_out})

        formatted_phases.append({"name": phase_name, "description": "", "modules": phase_modules})

    if not any((ph.get("modules") or []) for ph in formatted_phases) and module_estimates:
        # Fallback to a single phase when editor phases don't line up with moduleEstimates.
        fallback_modules: list[dict[str, Any]] = []
        for module_name, module_est in module_lookup.items():
            module_role_split = MODULE_ROLE_SPLITS.get(module_name, {"FE": 0.2, "BE": 0.55, "AI": 0.0, "QA": 0.15, "PM": 0.1})
            features_out: list[dict[str, Any]] = []
            for feat in module_est.get("featureEstimates", []) or []:
                if not isinstance(feat, dict):
                    continue
                feature_name = _clean_feature_title(feat.get("feature") or "")
                raw_feature_text = str(feat.get("feature") or "").strip()
                if "?: " in raw_feature_text or raw_feature_text.strip().endswith("?"):
                    continue
                if re.match(r"^(which|what|who|when|where|why|how)\b", raw_feature_text.strip(), flags=re.I):
                    continue
                total_hours = int(feat.get("hours") or 0)
                if not feature_name or total_hours <= 0:
                    continue
                tasks = _catalog_tasks(module_name, feature_name) or _heuristic_tasks(module_name, feature_name)
                role_hours = _split_total(total_hours, module_role_split)
                per_task_roles = _alloc_role_hours_across_tasks(role_hours, tasks)
                subtasks_out: list[dict[str, Any]] = []
                for idx, task in enumerate(tasks):
                    alloc = per_task_roles[idx]
                    task_total = int(sum(alloc.values()))
                    subtasks_out.append(
                        {
                            "description": task.get("description", ""),
                            "complexity": _infer_complexity(task_total),
                            "fe": alloc["FE"],
                            "be": alloc["BE"],
                            "ai": alloc["AI"],
                            "qa": alloc["QA"],
                            "pm": alloc["PM"],
                            "notes": _notes_for_layer(str(task.get("layer") or "")),
                        }
                    )
                features_out.append({"feature_name": feature_name, "subtasks": subtasks_out})
            if features_out:
                fallback_modules.append({"module_name": module_name, "features": features_out})
        formatted_phases = [{"name": "PHASE 1 - MVP", "description": "", "modules": fallback_modules}]

    exporter = DetailedExcelExporter({"project_name": project_name, "phases": formatted_phases})
    return exporter.generate_bytes()
