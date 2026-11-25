from django import forms
from django.utils.html import format_html, mark_safe
from .models import Category, SubCategory

class SimpleCategorySubcategoryWidget(forms.Widget):
    """
    A simple, clean, and intuitive Category & Subcategory selector for the Product Admin.
    Organizes categories and their subcategories into clear visual cards with checkboxes,
    plus quick dropdown selection and live status summary.
    """
    template_name = None

    def render(self, name, value, attrs=None, renderer=None):
        categories = list(Category.objects.prefetch_related('subcategories').all().order_by('categoriename'))
        
        selected_cat_ids = set()
        selected_subcat_ids = set()

        if isinstance(value, dict):
            selected_cat_ids = set(value.get('category_ids', []))
            selected_subcat_ids = set(value.get('subcategory_ids', []))
        elif hasattr(value, '__iter__'):
            for item in value:
                if isinstance(item, int):
                    selected_cat_ids.add(item)
                elif isinstance(item, Category):
                    selected_cat_ids.add(item.id)

        cards_html = []
        dropdown_cat_options = ['<option value="">-- Quick Select Category --</option>']

        for cat in categories:
            is_cat_checked = cat.id in selected_cat_ids
            cat_checked_attr = 'checked="checked"' if is_cat_checked else ''
            subcats = list(cat.subcategories.all())
            
            dropdown_cat_options.append(f'<option value="{cat.id}">{cat.categoriename}</option>')

            subcats_html = []
            for sub in subcats:
                is_sub_checked = sub.id in selected_subcat_ids
                sub_checked_attr = 'checked="checked"' if is_sub_checked else ''
                subcats_html.append(f"""
                    <label class="subcat-item" style="display: flex; align-items: center; padding: 4px 6px; margin: 2px 0; border-radius: 4px; font-size: 12px; color: #334155; cursor: pointer; transition: background 0.15s;" onmouseover="this.style.background='#f1f5f9'" onmouseout="this.style.background='transparent'">
                        <input type="checkbox" name="matrix_subcategories" value="{sub.id}" data-parent-cat="{cat.id}" class="subcat-cb" {sub_checked_attr} style="margin-right: 7px; cursor: pointer;" onchange="onSubcatToggled(this)">
                        <span>{sub.subcategory}</span>
                    </label>
                """)

            if not subcats_html:
                subcats_html.append('<div style="font-size: 11px; color: #94a3b8; font-style: italic; padding: 4px 6px;">No subcategories</div>')

            subcats_content = "".join(subcats_html)

            cards_html.append(f"""
                <div class="cat-card" data-cat-id="{cat.id}" data-cat-name="{cat.categoriename.lower()}" style="border: 1px solid {'#93c5fd' if is_cat_checked else '#e2e8f0'}; border-radius: 6px; background: {'#f8faff' if is_cat_checked else '#ffffff'}; overflow: hidden; display: flex; flex-direction: column;">
                    <!-- Card Header -->
                    <div style="background: {'#eff6ff' if is_cat_checked else '#f8fafc'}; padding: 8px 12px; border-bottom: 1px solid {'#dbeafe' if is_cat_checked else '#e2e8f0'}; display: flex; justify-content: space-between; align-items: center;">
                        <label style="display: flex; align-items: center; font-weight: 600; font-size: 13px; color: #1e293b; cursor: pointer; margin: 0;">
                            <input type="checkbox" name="matrix_categories" value="{cat.id}" class="cat-cb" data-cat-id="{cat.id}" {cat_checked_attr} style="margin-right: 8px; width: 16px; height: 16px; cursor: pointer;" onchange="onCatToggled(this)">
                            <span>{cat.categoriename}</span>
                        </label>
                        <button type="button" onclick="toggleSubcatsForCat({cat.id})" style="background: none; border: none; color: #4f46e5; font-size: 11px; font-weight: 500; cursor: pointer; padding: 2px 4px; text-decoration: underline;">
                            Toggle all
                        </button>
                    </div>
                    <!-- Subcategories List -->
                    <div style="padding: 6px 10px; max-height: 140px; overflow-y: auto;">
                        {subcats_content}
                    </div>
                </div>
            """)

        cards_grid = "".join(cards_html)
        dropdown_options_html = "".join(dropdown_cat_options)

        html = f"""
        <div id="simple-cat-container" style="background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; padding: 14px; margin-top: 4px;">
            <!-- Top Controls -->
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 12px; padding-bottom: 10px; border-bottom: 1px solid #f1f5f9;">
                <div style="display: flex; align-items: center; gap: 8px;">
                    <span style="font-weight: 600; font-size: 13px; color: #334155;">Quick Add from Dropdown:</span>
                    <select id="quick-cat-dropdown" onchange="addFromCatDropdown(this)" style="padding: 5px 10px; font-size: 12px; border: 1px solid #cbd5e1; border-radius: 4px; background: #fff; cursor: pointer;">
                        {dropdown_options_html}
                    </select>
                </div>
                <div style="display: flex; align-items: center; gap: 8px;">
                    <input type="text" placeholder="🔍 Search categories/subcategories..." onkeyup="filterCatCards(this.value)" style="padding: 5px 10px; font-size: 12px; border: 1px solid #cbd5e1; border-radius: 4px; width: 220px;">
                    <button type="button" onclick="clearAllSelections()" style="padding: 4px 8px; font-size: 11px; color: #dc2626; background: #fee2e2; border: 1px solid #fecaca; border-radius: 4px; cursor: pointer; font-weight: 500;">
                        Clear All
                    </button>
                </div>
            </div>

            <!-- Categories & Subcategories Grid -->
            <div id="cat-cards-grid" style="display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 10px;">
                {cards_grid}
            </div>

            <!-- Status Indicator -->
            <div style="margin-top: 12px; padding: 8px 12px; background: #f8fafc; border-radius: 6px; border: 1px solid #e2e8f0; font-size: 12px; color: #475569; display: flex; justify-content: space-between; align-items: center;">
                <div>
                    <strong>Selected:</strong> <span id="cat-selection-summary" style="color: #2563eb; font-weight: 600;">None</span>
                </div>
                <div style="font-size: 11px; color: #64748b;">
                    💡 Tip: Checking any subcategory automatically selects its parent category.
                </div>
            </div>
        </div>

        <script>
        function updateCatSummary() {{
            const checkedCats = Array.from(document.querySelectorAll('.cat-cb:checked')).map(c => {{
                return c.closest('label').querySelector('span').textContent.trim();
            }});
            const checkedSubcatsCount = document.querySelectorAll('.subcat-cb:checked').length;
            const summaryEl = document.getElementById('cat-selection-summary');
            if (summaryEl) {{
                if (checkedCats.length === 0) {{
                    summaryEl.textContent = 'None';
                    summaryEl.style.color = '#94a3b8';
                }} else {{
                    summaryEl.textContent = checkedCats.join(', ') + ' (' + checkedSubcatsCount + ' subcategories selected)';
                    summaryEl.style.color = '#2563eb';
                }}
            }}
            // Update Card visual styles
            document.querySelectorAll('.cat-card').forEach(card => {{
                const catCb = card.querySelector('.cat-cb');
                const hasCheckedSub = card.querySelectorAll('.subcat-cb:checked').length > 0;
                if (catCb && (catCb.checked || hasCheckedSub)) {{
                    card.style.borderColor = '#93c5fd';
                    card.style.background = '#f8faff';
                }} else {{
                    card.style.borderColor = '#e2e8f0';
                    card.style.background = '#ffffff';
                }}
            }});
        }}

        function onCatToggled(cb) {{
            updateCatSummary();
        }}

        function onSubcatToggled(cb) {{
            const catId = cb.getAttribute('data-parent-cat');
            const parentCatCb = document.querySelector('.cat-cb[data-cat-id="' + catId + '"]');
            if (cb.checked && parentCatCb && !parentCatCb.checked) {{
                parentCatCb.checked = true;
            }}
            updateCatSummary();
        }}

        function toggleSubcatsForCat(catId) {{
            const parentCatCb = document.querySelector('.cat-cb[data-cat-id="' + catId + '"]');
            const subcats = document.querySelectorAll('.subcat-cb[data-parent-cat="' + catId + '"]');
            if (!subcats.length) {{
                if (parentCatCb) parentCatCb.checked = !parentCatCb.checked;
                updateCatSummary();
                return;
            }}
            const anyUnchecked = Array.from(subcats).some(s => !s.checked);
            subcats.forEach(s => s.checked = anyUnchecked);
            if (parentCatCb) parentCatCb.checked = anyUnchecked;
            updateCatSummary();
        }}

        function addFromCatDropdown(sel) {{
            const catId = sel.value;
            if (!catId) return;
            const catCb = document.querySelector('.cat-cb[data-cat-id="' + catId + '"]');
            if (catCb) {{
                catCb.checked = true;
                catCb.scrollIntoView({{ behavior: 'smooth', block: 'nearest' }});
            }}
            sel.value = '';
            updateCatSummary();
        }}

        function clearAllSelections() {{
            document.querySelectorAll('.cat-cb').forEach(c => c.checked = false);
            document.querySelectorAll('.subcat-cb').forEach(s => s.checked = false);
            updateCatSummary();
        }}

        function filterCatCards(q) {{
            q = (q || '').toLowerCase().trim();
            document.querySelectorAll('.cat-card').forEach(card => {{
                const text = card.textContent.toLowerCase();
                card.style.display = (!q || text.includes(q)) ? 'flex' : 'none';
            }});
        }}

        document.addEventListener('DOMContentLoaded', updateCatSummary);
        setTimeout(updateCatSummary, 300);
        </script>
        """
        return mark_safe(html)
