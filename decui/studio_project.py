"""Stable Studio imports for the editor, Python importer and existing applications.

Edit project operations in studio_model, definitions in studio_schema and built-in
examples in studio_templates. The strict exporter and the tolerant editor use the
same layout, rules, report and seed generators where applicable.
"""

from __future__ import annotations

from .studio_layout import (
    _format_call,
    _iter_form_nodes,
    _rename_form_field,
    _rename_form_table,
    default_form_for_entity,
    field_source,
    form_source,
)
from .studio_model import (
    StudioProject,
    _rename_key,
)
from .studio_reports import (
    _report_chart_source,
    _report_column_source,
    entity_report_fields,
    entity_report_source,
    register_report_columns,
    register_report_source,
    report_group_source,
)
from .studio_rules import (
    PARENT_ROLLUP_OPERATIONS,
    _ARITHMETIC_OPS,
    _COMPARE_OPS,
    _TOTAL_OPS,
    _calc_split_target,
    _quantize_expr,
    calculations_and_validations_source,
    movement_compatible,
    movement_fields,
    movement_source,
    movement_validation_source,
    parent_rollup_source,
    studio_date_fields,
    studio_status_fields,
)
from .studio_schema import (
    AGGREGATE_TYPES,
    ALIGN_TYPES,
    CURRENCY_PRESETS,
    DESCRIPTION_FILENAME,
    DIMENSION_TYPES,
    ENTITY_TYPES,
    FIELD_TYPES,
    FORM_BUILTIN_BUTTONS,
    FORM_LABEL_STYLES,
    FORM_NODE_KINDS,
    INFORMATION_RESOURCE_TYPES,
    NUMBERING_PATTERNS,
    REGISTER_TYPES,
    RESERVED_FIELDS,
    RESOURCE_TYPES,
    StudioCalculation,
    StudioDiagnostic,
    StudioEntity,
    StudioField,
    StudioFormConfig,
    StudioFormNode,
    StudioMovement,
    StudioPrintForm,
    StudioRegister,
    StudioRegisterMember,
    StudioReminder,
    StudioReport,
    StudioSeed,
    StudioSourceSpan,
    StudioSyntaxError,
    StudioTablePart,
    StudioTransition,
    StudioValidation,
    StudioWorkflow,
    _CYRILLIC_TO_LATIN,
    _target_field_names,
    basis_column_options,
    basis_field_options,
    identifier,
    parse_choice_options,
    parse_studio_code,
    read_form_config,
    read_form_node,
    read_workflow,
    studio_command_methods,
    suggest_identifier,
    validate_basis_tables,
)
from .studio_seeds import (
    _initial_data_plan,
    _normalize_seed_dates,
    _validate_seed_scalar,
    initial_data_source,
    sync_initial_data,
)
from .studio_templates import (
    approval_template,
    crm_delivery_template,
    goal_template,
    invoice_template,
    order_invoice_template,
    purchase_prices_template,
)
