import json
import os
from django import forms
from django.template.loader import render_to_string
from django.utils.html import escape, format_html, mark_safe
from .models import Category, SubCategory


IMAGE_WIDGET_ASSETS_HTML = """
<style id="omindri-img-widget-styles">
  .omindri-img-widget {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 8px 10px;
    border: 1px solid var(--hairline-color, #d8dee6);
    border-radius: 8px;
    background: var(--darkened-bg, #f8fafc);
    max-width: 460px;
    box-sizing: border-box;
  }
  .omindri-img-preview-box {
    width: 72px;
    height: 72px;
    flex-shrink: 0;
    border-radius: 6px;
    border: 1px solid var(--hairline-color, #cbd5e1);
    background: var(--body-bg, #ffffff);
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
  }
  .omindri-img-thumb {
    width: 72px;
    height: 72px;
    object-fit: cover;
    display: block;
    transition: opacity 0.2s ease;
  }
  .omindri-img-placeholder {
    font-size: 11px;
    color: #94a3b8;
    text-align: center;
    padding: 4px;
  }
  .omindri-video-badge {
    display: inline-block;
    padding: 4px 8px;
    border-radius: 4px;
    background: #1e293b;
    color: #f8fafc;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.05em;
  }
  .omindri-img-controls {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 5px;
  }
  .omindri-img-current {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 11px;
    line-height: 1.3;
  }
  .omindri-img-current a {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    max-width: 190px;
    display: inline-block;
    font-weight: 600;
  }
  .omindri-img-clear-label {
    display: inline-flex !important;
    align-items: center;
    gap: 4px;
    color: #dc2626 !important;
    font-weight: 600 !important;
    font-size: 11px !important;
    cursor: pointer;
    margin: 0 !important;
    padding: 0 !important;
    width: auto !important;
    float: none !important;
  }
  .omindri-img-file-input {
    font-size: 12px;
    max-width: 100%;
    cursor: pointer;
  }
  .omindri-img-status {
    font-size: 11px;
    font-weight: 600;
    line-height: 1.3;
  }
  .omindri-img-status.is-new {
    color: #15803d;
  }
  .omindri-img-status.is-removing {
    color: #dc2626;
  }
</style>
<script>
  if (!window.omindriPreviewImage) {
    window.omindriPreviewImage = function(input) {
      var wrap = input.closest('.omindri-img-widget');
      if (!wrap) return;
      var isVideo = wrap.getAttribute('data-is-video') === '1';
      var statusEl = wrap.querySelector('.omindri-img-status');
      var clearCb = wrap.querySelector('.omindri-img-clear-cb');
      var file = input.files && input.files[0];

      if (!file) {
        if (statusEl) {
          statusEl.style.display = 'none';
          statusEl.textContent = '';
        }
        return;
      }

      if (clearCb) {
        clearCb.checked = false;
      }

      if (!isVideo) {
        var box = wrap.querySelector('.omindri-img-preview-box');
        var img = wrap.querySelector('.omindri-img-thumb');
        var placeholder = wrap.querySelector('.omindri-img-placeholder');
        if (!img && box) {
          img = document.createElement('img');
          img.className = 'omindri-img-thumb';
          img.alt = 'New image preview';
          box.innerHTML = '';
          box.appendChild(img);
        }
        if (img) {
          if (img.dataset.blobUrl) {
            URL.revokeObjectURL(img.dataset.blobUrl);
          }
          var blobUrl = URL.createObjectURL(file);
          img.dataset.blobUrl = blobUrl;
          img.src = blobUrl;
          img.style.display = 'block';
          img.style.opacity = '1';
        }
        if (placeholder) {
          placeholder.style.display = 'none';
        }
      }

      if (statusEl) {
        statusEl.className = 'omindri-img-status is-new';
        statusEl.textContent = 'Selected: ' + file.name + ' (click Save to apply)';
        statusEl.style.display = 'block';
      }
    };

    window.omindriToggleClearImage = function(cb) {
      var wrap = cb.closest('.omindri-img-widget');
      if (!wrap) return;
      var img = wrap.querySelector('.omindri-img-thumb');
      var fileInput = wrap.querySelector('.omindri-img-file-input');
      var statusEl = wrap.querySelector('.omindri-img-status');

      if (cb.checked) {
        if (fileInput) fileInput.value = '';
        if (img) img.style.opacity = '0.3';
        if (statusEl) {
          statusEl.className = 'omindri-img-status is-removing';
          statusEl.textContent = 'Will be removed when you click Save';
          statusEl.style.display = 'block';
        }
      } else {
        if (img) img.style.opacity = '1';
        if (statusEl) {
          statusEl.style.display = 'none';
          statusEl.textContent = '';
        }
      }
    };
  }
</script>
"""


class ImagePreviewClearableFileInput(forms.ClearableFileInput):
    """
    Clearable file upload widget with live thumbnail preview, instant local preview
    when replacing an image, and a Remove checkbox. Works inside Django Admin inlines.
    """
    template_name = 'admin/widgets/image_preview_file_input.html'
    is_video = False

    def __init__(self, attrs=None):
        default_attrs = {'accept': 'video/*' if self.is_video else 'image/*'}
        if attrs:
            default_attrs.update(attrs)
        super().__init__(attrs=default_attrs)

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        widget_ctx = context['widget']
        widget_ctx['is_video'] = self.is_video
        file_name = getattr(value, 'name', '') if value else ''
        widget_ctx['display_filename'] = os.path.basename(file_name) if file_name else ''
        return context

    def render(self, name, value, attrs=None, renderer=None):
        context = self.get_context(name, value, attrs)
        return mark_safe(render_to_string(self.template_name, context))


class VideoPreviewClearableFileInput(ImagePreviewClearableFileInput):
    is_video = True


RICH_TEXT_EDITOR_ASSETS_HTML = """
<style id="omindri-rte-styles">
  .omindri-tinymce-field {
    width: 100%;
    max-width: 980px;
  }
  .omindri-tinymce-field .tox-tinymce {
    border-radius: 10px !important;
    border: 1px solid #d5dbe3 !important;
    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.08);
    overflow: hidden;
  }
  .omindri-tinymce-field .tox-statusbar {
    border-top: 1px solid #e2e8f0 !important;
  }
</style>
<script>
  (function() {
    if (window.__omindriTinymceBootstrapped) return;
    window.__omindriTinymceBootstrapped = true;

    function initOmindriTinymce() {
      if (!window.tinymce) return;
      var textareas = document.querySelectorAll('textarea[data-omindri-tinymce="1"]');
      if (!textareas.length) return;

      textareas.forEach(function(ta) {
        if (ta.dataset.tinymceInit === '1') return;
        ta.dataset.tinymceInit = '1';

        var targetHeight = parseInt(ta.getAttribute('data-height') || '420', 10);
        window.tinymce.init({
          target: ta,
          license_key: 'gpl',
          skin: 'oxide',
          content_css: 'default',
          height: targetHeight,
          menubar: 'file edit view insert format tools table help',
          plugins: [
            'advlist', 'autolink', 'lists', 'link', 'image', 'charmap', 'preview',
            'anchor', 'searchreplace', 'visualblocks', 'code', 'fullscreen',
            'insertdatetime', 'media', 'table', 'help', 'wordcount'
          ],
          toolbar:
            'undo redo | bold italic underline strikethrough | ' +
            'alignleft aligncenter alignright alignjustify | outdent indent | ' +
            'blocks fontfamily fontsize | forecolor backcolor | ' +
            'bullist numlist blockquote | link image table | removeformat code fullscreen',
          toolbar_mode: 'sliding',
          statusbar: true,
          elementpath: true,
          resize: true,
          branding: false,
          promotion: false,
          entity_encoding: 'raw',
          convert_urls: false,
          relative_urls: false,
          content_style:
            'body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; ' +
            'font-size: 15px; line-height: 1.65; color: #111827; padding: 8px 14px; } ' +
            'p { margin: 0 0 12px 0; } ' +
            'h2, h3, h4 { color: #111827; margin: 16px 0 8px 0; } ' +
            'ul, ol { margin: 8px 0 12px 0; padding-left: 24px; }',
          setup: function(editor) {
            var userEdited = false;

            editor.on('input change undo redo ExecCommand PastePostProcess', function() {
              if (editor.isDirty()) {
                userEdited = true;
                editor.save();
              }
            });

            var form = ta.closest('form');
            if (form) {
              form.addEventListener('submit', function() {
                if (userEdited || editor.isDirty()) {
                  editor.save();
                }
              });
            }
          }
        });
      });
    }

    function loadTinymceScript(urls, idx) {
      if (window.tinymce) {
        initOmindriTinymce();
        return;
      }
      if (idx >= urls.length) return;
      var s = document.createElement('script');
      s.src = urls[idx];
      s.referrerPolicy = 'origin';
      s.onload = initOmindriTinymce;
      s.onerror = function() {
        loadTinymceScript(urls, idx + 1);
      };
      document.head.appendChild(s);
    }

    function start() {
      loadTinymceScript([
        'https://cdn.jsdelivr.net/npm/tinymce@7/tinymce.min.js',
        'https://unpkg.com/tinymce@7/tinymce.min.js'
      ], 0);
    }

    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', start);
    } else {
      start();
    }
  })();
</script>
"""


class RichTextEditorWidget(forms.Textarea):
    """
    TinyMCE WYSIWYG rich-text editor widget (File/Edit/View/Insert/Format/Tools/Table/Help).
    Preserves existing HTML/plain-text descriptions byte-for-byte unless edited.
    """
    template_name = 'admin/widgets/rich_text_editor.html'

    def __init__(self, attrs=None, min_height=420, placeholder='Write product description...'):
        self.min_height = min_height
        self.placeholder = placeholder
        super().__init__(attrs=attrs)

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        context['widget']['min_height'] = self.min_height
        context['widget']['placeholder'] = self.placeholder
        return context

    def render(self, name, value, attrs=None, renderer=None):
        context = self.get_context(name, value, attrs)
        return mark_safe(render_to_string(self.template_name, context))

class SimpleCategorySubcategoryWidget(forms.Widget):
    """
    Clean two-box single-select Category & dependent Subcategory selector for Product Admin.
    - Box 1: Single Category dropdown.
    - Box 2: Single Subcategory dropdown (subcategories only appear after selecting a Category).
    """
    template_name = None

    def render(self, name, value, attrs=None, renderer=None):
        categories = list(
            Category.objects.prefetch_related('subcategories').all().order_by('categoriename')
        )

        selected_cat_id = None
        selected_subcat_id = None

        if isinstance(value, dict):
            cat_ids = value.get('category_ids') or []
            subcat_ids = value.get('subcategory_ids') or []
            if subcat_ids:
                selected_subcat_id = int(subcat_ids[0])
            if cat_ids:
                selected_cat_id = int(cat_ids[0])
        elif hasattr(value, '__iter__'):
            for item in value:
                if isinstance(item, int):
                    selected_cat_id = item
                    break
                elif isinstance(item, Category):
                    selected_cat_id = item.id
                    break

        subcat_map = {}
        cat_options = ['<option value="">-- Select Category --</option>']

        # If a subcategory is pre-selected, ensure its parent category is the selected category
        if selected_subcat_id is not None:
            for cat in categories:
                for sub in cat.subcategories.all():
                    if sub.id == selected_subcat_id:
                        selected_cat_id = cat.id
                        break

        for cat in categories:
            subs = sorted(cat.subcategories.all(), key=lambda s: (s.subcategory or '').lower())
            subcat_map[str(cat.id)] = [
                {'id': str(s.id), 'name': s.subcategory} for s in subs
            ]
            selected_attr = ' selected="selected"' if cat.id == selected_cat_id else ''
            cat_options.append(
                f'<option value="{cat.id}"{selected_attr}>{escape(cat.categoriename)}</option>'
            )

        # Build initial Subcategory options strictly for the currently selected Category
        subcat_options = []
        subcat_disabled_attr = ''
        if selected_cat_id is not None and str(selected_cat_id) in subcat_map:
            matching_subs = subcat_map[str(selected_cat_id)]
            if matching_subs:
                subcat_options.append('<option value="">-- Select Subcategory --</option>')
                for sub in matching_subs:
                    sub_sel = ' selected="selected"' if str(selected_subcat_id) == sub['id'] else ''
                    subcat_options.append(
                        f'<option value="{sub["id"]}"{sub_sel}>{escape(sub["name"])}</option>'
                    )
            else:
                subcat_options.append('<option value="">-- No subcategories available --</option>')
                subcat_disabled_attr = ' disabled="disabled"'
        else:
            subcat_options.append('<option value="">-- Select a category first --</option>')
            subcat_disabled_attr = ' disabled="disabled"'

        subcat_map_json = json.dumps(subcat_map)
        cat_options_html = "".join(cat_options)
        subcat_options_html = "".join(subcat_options)

        html = f"""
        <div id="omindri-cat-subcat-boxes" style="display: flex; flex-wrap: wrap; gap: 16px; max-width: 680px; align-items: flex-start;">
            <div style="flex: 1 1 260px; min-width: 240px;">
                <label for="omindri-category-select" style="display: block; font-size: 12px; font-weight: 600; margin-bottom: 6px; color: var(--body-fg, #1e293b); float: none; width: auto; padding: 0;">
                    Category
                </label>
                <select id="omindri-category-select"
                        name="matrix_categories"
                        onchange="omindriOnCategoryChange(this.value)"
                        style="width: 100%; height: 38px; padding: 6px 10px; font-size: 13px; border: 1px solid var(--border-color, #cbd5e1); border-radius: 6px; background: var(--body-bg, #ffffff); color: var(--body-fg, #1e293b); cursor: pointer;">
                    {cat_options_html}
                </select>
            </div>

            <div id="omindri-subcategory-box" style="flex: 1 1 260px; min-width: 240px;">
                <label for="omindri-subcategory-select" style="display: block; font-size: 12px; font-weight: 600; margin-bottom: 6px; color: var(--body-fg, #1e293b); float: none; width: auto; padding: 0;">
                    Subcategory
                </label>
                <select id="omindri-subcategory-select"
                        name="matrix_subcategories"
                        {subcat_disabled_attr}
                        style="width: 100%; height: 38px; padding: 6px 10px; font-size: 13px; border: 1px solid var(--border-color, #cbd5e1); border-radius: 6px; background: var(--body-bg, #ffffff); color: var(--body-fg, #1e293b); cursor: pointer;">
                    {subcat_options_html}
                </select>
            </div>
        </div>

        <script>
        (function() {{
            var SUBCAT_MAP = {subcat_map_json};

            window.omindriOnCategoryChange = function(catId) {{
                var subSelect = document.getElementById('omindri-subcategory-select');
                if (!subSelect) return;

                subSelect.innerHTML = '';

                if (!catId) {{
                    var placeholder = document.createElement('option');
                    placeholder.value = '';
                    placeholder.textContent = '-- Select a category first --';
                    subSelect.appendChild(placeholder);
                    subSelect.disabled = true;
                    return;
                }}

                var list = SUBCAT_MAP[String(catId)] || [];
                if (!list.length) {{
                    var emptyOpt = document.createElement('option');
                    emptyOpt.value = '';
                    emptyOpt.textContent = '-- No subcategories available --';
                    subSelect.appendChild(emptyOpt);
                    subSelect.disabled = true;
                    return;
                }}

                var defaultOpt = document.createElement('option');
                defaultOpt.value = '';
                defaultOpt.textContent = '-- Select Subcategory --';
                subSelect.appendChild(defaultOpt);

                list.forEach(function(item) {{
                    var opt = document.createElement('option');
                    opt.value = item.id;
                    opt.textContent = item.name;
                    subSelect.appendChild(opt);
                }});
                subSelect.disabled = false;
            }};
        }})();
        </script>
        """
        return mark_safe(html)
