"""Built-in editable project templates for DECUI Studio."""

from __future__ import annotations

from .studio_model import StudioProject
from .studio_schema import (
    StudioCalculation,
    StudioEntity,
    StudioField,
    StudioMovement,
    StudioPrintForm,
    StudioRegister,
    StudioRegisterMember,
    StudioReport,
    StudioSeed,
    StudioTablePart,
    StudioTransition,
    StudioValidation,
    StudioWorkflow,
)


def goal_template() -> StudioProject:
    """Starter with related records and a report that can be edited in Studio."""
    return StudioProject(
        title="Мои цели",
        app_id="studio-goals",
        entities=[
            StudioEntity("Goal", "Цели", section="Планирование", fields=[
                StudioField("name", "Название", required=True),
                StudioField("deadline", "Срок", "DateTime", required=True),
            ]),
            StudioEntity("Task", "Задачи", section="Планирование", fields=[
                StudioField("name", "Название", required=True),
                StudioField("goal", "Цель", "Ref", required=True, target="Goal", related_list="Задачи цели"),
                StudioField("description", "Описание", multiline=True),
                StudioField("deadline", "Срок", "DateTime", required=True),
                StudioField("is_completed", "Выполнено", "Boolean"),
            ], code=(
                "def before_save(self, db: Database) -> None:\n"
                "    goal = db.get(Goal, self.goal)\n"
                "    if goal is not None and self.deadline > goal.deadline:\n"
                '        raise ValueError("Срок задачи не может быть позже срока цели.")'
            )),
        ],
        imports="from typing import ClassVar\n\nfrom decui import Column, Database, Report, report",
        logic=(
            "@report\n"
            "class OpenTasks(Report):\n"
            '    title = "Открытые задачи"\n'
            "    auto_run = True\n"
            "    columns: ClassVar[list[Column]] = [\n"
            '        Column("Задача", "name", width=0),\n'
            '        Column("Срок", "deadline", width=170),\n'
            "    ]\n\n"
            "    def execute(self, db: Database, **params: object) -> list[dict[str, object]]:\n"
            "        return [\n"
            '            {"name": task.name, "deadline": task.deadline.strftime("%d.%m.%Y %H:%M")}\n'
            '            for task in db.filter(Task, is_completed=False, order_by="deadline")\n'
            "        ]\n\n\n"
            "def configure_app(app: ERPApplication) -> None:\n"
            "    app.enable_reminders([Task])"
        ),
    )


def invoice_template() -> StudioProject:
    """Invoice and item catalog with editable line items."""
    return StudioProject(
        title="Товары и накладные",
        app_id="studio-invoices",
        entities=[
            StudioEntity("Product", "Товары", section="Склад", fields=[
                StudioField("name", "Название", required=True),
                StudioField("price", "Цена", kind="Decimal", required=True, default="0.00"),
            ]),
            StudioEntity(
                "Invoice", "Накладные", kind="Документ", section="Склад", numbering_prefix="INV",
                print_form=StudioPrintForm("Товарная накладная", ["number", "date"], {
                    "Items": ["product", "quantity", "price"],
                }),
                movements=[StudioMovement("Stock", "Items", mapping={
                    "product": "row:product", "quantity": "row:quantity",
                })],
                table_parts=[StudioTablePart("Items", "Товары накладной", fields=[
                    StudioField("product", "Товар", kind="Ref", required=True, target="Product"),
                    StudioField("quantity", "Количество", kind="Integer", required=True, default="1"),
                    StudioField("price", "Цена", kind="Decimal", required=True, default="0.00"),
                ])],
            ),
        ],
        initial_data=[
            StudioSeed("paper", "Product", {"name": "Бумага А4", "price": "380.00"}),
            StudioSeed("pens", "Product", {"name": "Ручки синие", "price": "28.50"}),
            StudioSeed("delivery", "Invoice", tables={"Items": [
                {"product": "paper", "quantity": "12", "price": "380.00"},
                {"product": "pens", "quantity": "40", "price": "28.50"},
            ]}),
        ],
        registers=[StudioRegister("Stock", members=[
            StudioRegisterMember("product", "Товар", "Измерение", "Ссылка", "Product"),
            StudioRegisterMember("quantity", "Количество", "Ресурс", "Целое"),
        ])],
        reports=[
            StudioReport("ProductPrices", "Цены товаров", "Product", ["name", "price"], "name"),
            StudioReport(
                "WarehouseBalances", "Остатки товаров", "Stock", ["product", "quantity"],
                order_by="product", ref_filter="product", source_kind="register", as_of=True, totals=True,
            ),
        ],
    )


def order_invoice_template() -> StudioProject:
    """Order with seeded lines that can be turned into a stock invoice."""
    project = invoice_template()
    project.title = "Заказы и накладные"
    project.app_id = "studio-order-invoices"
    invoice = project.entities[1]
    invoice.fields.extend((
        StudioField(
            "order_ref", "Заказ", "Ref", required=True, target="SalesOrder",
            related_list="Накладные по заказу", create_from="Создать накладную",
            basis_fields={"comment": "instructions"},
            basis_tables={
                "Items": {"source": "Lines", "columns": {
                    "product": "product", "quantity": "ordered_qty", "price": "price",
                }},
            },
        ),
        StudioField("comment", "Комментарий", multiline=True),
    ))
    project.entities.insert(1, StudioEntity(
        "SalesOrder", "Заказы", kind="Документ", section="Склад", numbering_prefix="ORD",
        fields=[StudioField("instructions", "Указания к поставке", multiline=True)],
        table_parts=[StudioTablePart("Lines", "Позиции заказа", [
            StudioField("product", "Товар", "Ref", required=True, target="Product"),
            StudioField("ordered_qty", "Заказано", "Integer", required=True, default="1"),
            StudioField("price", "Цена", "Decimal", required=True, default="0.00"),
        ])],
    ))
    project.initial_data[-1] = StudioSeed(
        "first_order", "SalesOrder", {"instructions": "Доставить до обеда"},
        tables={"Lines": [
            {"product": "paper", "ordered_qty": "12", "price": "380.00"},
            {"product": "pens", "ordered_qty": "40", "price": "28.50"},
        ]},
    )
    return project


def approval_template() -> StudioProject:
    project = invoice_template()
    project.title = "Согласование накладных"
    project.app_id = "studio-invoice-approval"
    project.entities[1].workflow = StudioWorkflow(
        ["Черновик", "На согласовании", "Согласовано"], "Черновик",
        [
            StudioTransition("Отправить", "Черновик", "На согласовании"),
            StudioTransition("Вернуть на доработку", "На согласовании", "Черновик"),
            StudioTransition("Согласовать", "На согласовании", "Согласовано"),
        ],
        ["Согласовано"],
    )
    return project


def crm_delivery_template() -> StudioProject:
    """CRM, addresses with choice_filter, auto-filled prices, and line-item sales report."""
    return StudioProject(
        title="CRM и доставка",
        app_id="studio-crm-delivery",
        start_target="DeliveryOrder",
        entities=[
            StudioEntity("Customer", "Клиенты", section="Продажи", fields=[
                StudioField("name", "Наименование", required=True),
                StudioField("phone", "Телефон"),
                StudioField("tags", "Категория", kind="Choice", choices="VIP, Розница, Опт", multi=True),
            ]),
            StudioEntity("Address", "Адреса доставки", section="Продажи", fields=[
                StudioField("owner", "Клиент", kind="Ref", required=True, target="Customer",
                            related_list="Адреса клиента"),
                StudioField("name", "Адрес", required=True),
            ]),
            StudioEntity("Product", "Товары", section="Склад", fields=[
                StudioField("name", "Название", required=True, unique=True),
                StudioField("price", "Цена", kind="Decimal", required=True, default="0.00",
                            min_value="0", currency="RUB"),
            ]),
            StudioEntity(
                "DeliveryOrder", "Заказы на доставку", kind="Документ", section="Продажи",
                numbering_prefix="DLV", numbering_pattern="{prefix}-{year}-{seq:05d}",
                check_sequence=True,
                fields=[
                    StudioField("customer", "Клиент", kind="Ref", required=True, target="Customer",
                                auto_fill="phone"),
                    StudioField("phone", "Телефон клиента"),
                    StudioField("need_delivery", "Нужна доставка", kind="Boolean", default="True"),
                    StudioField("address", "Адрес доставки", kind="Ref", target="Address",
                                choice_filter={"owner": "customer"},
                                visibility_field="need_delivery", visibility_value=True,
                                required_when_visible=True),
                    StudioField("due_date", "Дата отгрузки", kind="Date", default="today"),
                    StudioField("total", "Итого", kind="Decimal", read_only=True, default="0.00", currency="RUB"),
                ],
                table_parts=[StudioTablePart("Items", "Позиции заказа", [
                    StudioField("product", "Товар", kind="Ref", required=True, target="Product", auto_fill="price"),
                    StudioField("quantity", "Количество", kind="Integer", required=True, default="1", min_value="1"),
                    StudioField("price", "Цена", kind="Decimal", required=True, default="0.00", min_value="0"),
                    StudioField("amount", "Сумма", kind="Decimal", read_only=True, default="0.00"),
                ])],
                code=(
                    "def before_save(self, db: Database) -> None:\n"
                    "    for row in self.Items:\n"
                    "        qty = PyDecimal(str(row.get('quantity') or 0))\n"
                    "        prc = PyDecimal(str(row.get('price') or 0))\n"
                    "        row['amount'] = qty * prc\n"
                    "    self.total = self.Items.total('amount')"
                ),
                print_form=StudioPrintForm("Заказ на доставку", ["number", "date", "customer", "phone", "total"], {
                    "Items": ["product", "quantity", "price", "amount"],
                }),
            ),
        ],
        imports="from decimal import Decimal as PyDecimal\n\nfrom decui import Database",
        initial_data=[
            StudioSeed("cust_alpha", "Customer", {"name": "ООО Альфа", "phone": "+7 900 111-22-33", "tags": "Опт"}),
            StudioSeed("addr_alpha", "Address", {"owner": "cust_alpha", "name": "ул. Ленина, д. 10"}),
            StudioSeed("prod_coffee", "Product", {"name": "Кофе в зёрнах", "price": "1250.00"}),
            StudioSeed("prod_tea", "Product", {"name": "Чай зелёный", "price": "450.00"}),
            StudioSeed(
                "order_1", "DeliveryOrder",
                {"customer": "cust_alpha", "phone": "+7 900 111-22-33", "address": "addr_alpha"},
                tables={"Items": [
                    {"product": "prod_coffee", "quantity": "2", "price": "1250.00"},
                    {"product": "prod_tea", "quantity": "3", "price": "450.00"},
                ]},
                post=True,
            ),
        ],
        reports=[
            StudioReport(
                "SalesLinesReport", "Продажи по строкам", "DeliveryOrder",
                columns=["number", "customer", "product", "quantity", "amount"],
                order_by="-number", ref_filter="customer",
                section="Отчёты/Продажи", table_part="Items",
                date_filter="date", posted_only=True, ref_filter_from_record=True,
                totals=True, group_by=["customer"],
                column_options={
                    "amount": {"aggregate": "sum", "format": "{:,.2f}", "suffix": " ₽", "align": "right"},
                },
            ),
        ],
    )


def purchase_prices_template() -> StudioProject:
    """Suppliers, periodic price register (get_latest), auto-calculated order lines, and chart report."""
    return StudioProject(
        title="Закупки и прайс-листы",
        app_id="studio-purchases",
        start_target="PurchaseOrder",
        entities=[
            StudioEntity("Supplier", "Поставщики", section="Закупки", fields=[
                StudioField("name", "Наименование", required=True, unique=True),
                StudioField("phone", "Телефон"),
            ]),
            StudioEntity("Product", "Товары", section="Склад", fields=[
                StudioField("name", "Название", required=True, unique=True),
                StudioField("price", "Базовая цена", kind="Decimal", default="0.00", min_value="0", currency="RUB"),
            ]),
            StudioEntity(
                "PriceSheet", "Установка цен", kind="Документ", section="Закупки", numbering_prefix="PRC",
                fields=[
                    StudioField("supplier", "Поставщик", kind="Ref", required=True, target="Supplier"),
                    StudioField("effective_date", "Действует с", kind="Date", required=True, default="today"),
                ],
                table_parts=[StudioTablePart("Items", "Позиции прайс-листа", [
                    StudioField("product", "Товар", kind="Ref", required=True, target="Product"),
                    StudioField("price", "Цена", kind="Decimal", required=True, default="0.00", min_value="0"),
                ])],
                movements=[StudioMovement(
                    "SupplierPrices", "Items", period_field="effective_date",
                    mapping={"product": "row:product", "supplier": "header:supplier", "price": "row:price"},
                )],
                validations=[StudioValidation("require_rows", "Items", message="Добавьте хотя бы одну цену в прайс-лист.")],
            ),
            StudioEntity(
                "PurchaseOrder", "Заказы поставщикам", kind="Документ", section="Закупки",
                numbering_prefix="PO", numbering_pattern="{prefix}-{year}-{seq:05d}",
                fields=[
                    StudioField("supplier", "Поставщик", kind="Ref", required=True, target="Supplier",
                                related_list="Заказы поставщику"),
                    StudioField("total", "Итого", kind="Decimal", read_only=True, default="0.00", currency="RUB"),
                ],
                table_parts=[StudioTablePart("Items", "Позиции заказа", [
                    StudioField("product", "Товар", kind="Ref", required=True, target="Product"),
                    StudioField("quantity", "Количество", kind="Integer", required=True, default="1", min_value="1"),
                    StudioField("price", "Цена", kind="Decimal", default="0.00", min_value="0"),
                    StudioField("amount", "Сумма", kind="Decimal", read_only=True, default="0.00"),
                ])],
                calculations=[
                    StudioCalculation(
                        target="Items.price", kind="lookup", source_part="Items",
                        register="SupplierPrices", resource="price", date_field="date",
                        dimension_map={"product": "row:product", "supplier": "header:supplier"},
                        only_if_empty=True,
                    ),
                    StudioCalculation(
                        target="Items.amount", kind="row_formula", source_part="Items",
                        left="quantity", operator="*", right="price",
                    ),
                    StudioCalculation(
                        target="total", kind="table_total", source_part="Items",
                        left="amount", operator="sum",
                    ),
                ],
                validations=[
                    StudioValidation("require_rows", "Items", message="Добавьте хотя бы одну позицию в заказ."),
                    StudioValidation("unique_rows", "Items", column="product", message="Товар в заказе указан дважды."),
                ],
                print_form=StudioPrintForm("Заказ поставщику", ["number", "date", "supplier", "total"], {
                    "Items": ["product", "quantity", "price", "amount"],
                }),
            ),
        ],
        registers=[
            StudioRegister("SupplierPrices", "Сведения", [
                StudioRegisterMember("product", "Товар", "Измерение", "Ссылка", "Product"),
                StudioRegisterMember("supplier", "Поставщик", "Измерение", "Ссылка", "Supplier"),
                StudioRegisterMember("price", "Цена", "Ресурс", "Десятичное"),
            ]),
        ],
        initial_data=[
            StudioSeed("sup_north", "Supplier", {"name": "ООО Север", "phone": "+7 901 100-20-30"}),
            StudioSeed("sup_south", "Supplier", {"name": "ООО Юг", "phone": "+7 902 400-50-60"}),
            StudioSeed("prod_paper", "Product", {"name": "Бумага А4", "price": "380.00"}),
            StudioSeed("prod_toner", "Product", {"name": "Тонер", "price": "1950.00"}),
            StudioSeed("prices_north", "PriceSheet", {"supplier": "sup_north"}, tables={"Items": [
                {"product": "prod_paper", "price": "360.00"},
                {"product": "prod_toner", "price": "1820.00"},
            ]}, post=True),
            StudioSeed("order_north", "PurchaseOrder", {"supplier": "sup_north"}, tables={"Items": [
                {"product": "prod_paper", "quantity": "10"},
                {"product": "prod_toner", "quantity": "2"},
            ]}, post=True),
        ],
        reports=[
            StudioReport(
                "CurrentSupplierPrices", "Актуальные цены поставщиков", "SupplierPrices",
                columns=["period", "supplier", "product", "price"],
                source_kind="register", as_of=True, latest_only=True, ref_filter="supplier",
                section="Отчёты/Закупки", ref_filter_from_record=True,
            ),
            StudioReport(
                "PurchasesBySupplier", "Закупки по поставщикам", "PurchaseOrder",
                columns=["number", "supplier", "product", "quantity", "amount"],
                section="Отчёты/Закупки", table_part="Items",
                date_filter="date", ref_filter="supplier", posted_only=True, ref_filter_from_record=True,
                totals=True, group_by=["supplier"],
                chart_label="supplier", chart_value="amount", chart_title="Закупки по поставщикам",
                column_options={
                    "amount": {"aggregate": "sum", "format": "{:,.2f}", "suffix": " ₽", "align": "right"},
                },
            ),
        ],
    )
