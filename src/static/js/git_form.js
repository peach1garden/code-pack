// Mobile-friendly tooltip toggle (tap ? icon).
function initTooltips() {
    document.querySelectorAll('.tooltip-trigger').forEach((trigger) => {
        trigger.addEventListener('click', (event) => {
            event.preventDefault();
            event.stopPropagation();
            const panel = trigger.parentElement?.querySelector('.tooltip-panel');

            if (!panel) {return;}

            const isOpen = panel.classList.contains('tooltip-open');

            document.querySelectorAll('.tooltip-panel.tooltip-open').forEach((openPanel) => {
                openPanel.classList.remove('tooltip-open', 'opacity-100', 'pointer-events-auto');
                openPanel.classList.add('opacity-0', 'pointer-events-none');
            });

            if (!isOpen) {
                panel.classList.add('tooltip-open', 'opacity-100', 'pointer-events-auto');
                panel.classList.remove('opacity-0', 'pointer-events-none');
            }
        });
    });

    document.addEventListener('click', () => {
        document.querySelectorAll('.tooltip-panel.tooltip-open').forEach((panel) => {
            panel.classList.remove('tooltip-open', 'opacity-100', 'pointer-events-auto');
            panel.classList.add('opacity-0', 'pointer-events-none');
        });
    });
}

function isAdvancedOptionActive() {
    const form = document.getElementById('ingestForm');

    if (!form) {return false;}

    const style = form.querySelector('[name="output_style"]:checked')?.value || 'digest';

    if (style !== 'digest') {return true;}

    const advancedFlags = [
        'compress',
        'remove_comments',
        'remove_empty_lines',
        'show_line_numbers',
        'output_parsable',
    ];

    if (advancedFlags.some((name) => form.querySelector(`[name="${name}"]`)?.checked)) {
        return true;
    }

    if (!form.querySelector('[name="file_summary"]')?.checked) {return true;}
    if (!form.querySelector('[name="directory_structure"]')?.checked) {return true;}

    return false;
}

function updateAdvancedSlowHint() {
    const hint = document.getElementById('advancedSlowHint');

    if (!hint) {return;}
    hint.classList.toggle('hidden', !isAdvancedOptionActive());
}

function bindAdvancedOptionListeners() {
    document.querySelectorAll('.advanced-option').forEach((el) => {
        el.addEventListener('change', updateAdvancedSlowHint);
    });
    updateAdvancedSlowHint();
}

function resetPackOptionsToDefaults() {
    const form = document.getElementById('ingestForm');

    if (!form) {return;}

    const digestRadio = form.querySelector('[name="output_style"][value="digest"]');

    if (digestRadio) {digestRadio.checked = true;}

    [
        ['compress', false],
        ['remove_comments', false],
        ['remove_empty_lines', false],
        ['show_line_numbers', false],
        ['output_parsable', false],
        ['file_summary', true],
        ['directory_structure', true],
    ].forEach(([name, checked]) => {
        const el = form.querySelector(`[name="${name}"]`);

        if (el) {el.checked = checked;}
    });

    const details = document.getElementById('advancedOptions');

    if (details) {details.open = false;}

    updateAdvancedSlowHint();
}

function bindResetPackOptionsListener() {
    document.getElementById('resetPackOptionsBtn')?.addEventListener('click', resetPackOptionsToDefaults);
}

// Show/hide the Personal-Access-Token section when the "Private repository" checkbox is toggled.
function toggleAccessSettings() {
    const container = document.getElementById('accessSettingsContainer');
    const examples = document.getElementById('exampleRepositories');
    const show = document.getElementById('showAccessSettings')?.checked;

    container?.classList.toggle('hidden', !show);
    examples?.classList.toggle('lg:mt-0', show);
}

function formatUploadBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes < 0) {return '';}
    if (bytes < 1024) {return `${bytes} B`;}
    if (bytes < 1024 * 1024) {return `${(bytes / 1024).toFixed(1)} KB`;}
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function getFolderSelectionSummary(files) {
    if (!files || files.length === 0) {return null;}

    const firstPath = files[0].webkitRelativePath || files[0].name;
    const rootName = firstPath.includes('/') ? firstPath.split('/')[0] : firstPath;

    let totalSize = 0;

    Array.from(files).forEach((file) => {
        totalSize += file.size || 0;
    });

    return {
        icon: '📁',
        label: `${rootName}（${files.length} 个文件，${formatUploadBytes(totalSize)}）`,
    };
}

function showUploadSelection(summary) {
    const container = document.getElementById('uploadSelection');
    const icon = document.getElementById('uploadSelectionIcon');
    const label = document.getElementById('uploadSelectionLabel');

    if (!container || !icon || !label || !summary) {return;}

    icon.textContent = summary.icon;
    label.textContent = summary.label;
    label.title = summary.label;
    container.classList.remove('hidden');
    container.classList.add('flex');
}

function hideUploadSelection() {
    const container = document.getElementById('uploadSelection');
    const label = document.getElementById('uploadSelectionLabel');

    if (!container) {return;}

    container.classList.add('hidden');
    container.classList.remove('flex');
    if (label) {
        label.textContent = '';
        label.removeAttribute('title');
    }
}

function clearUploadSelection() {
    const zipInput = document.getElementById('upload_zip');
    const folderInput = document.getElementById('upload_folder');

    if (zipInput) {zipInput.value = '';}
    if (folderInput) {folderInput.value = '';}
    hideUploadSelection();
}

function bindUploadSelectionListeners() {
    const zipInput = document.getElementById('upload_zip');
    const folderInput = document.getElementById('upload_folder');
    const clearButton = document.getElementById('uploadSelectionClear');

    if (!zipInput || !folderInput) {return;}

    zipInput.addEventListener('change', () => {
        const file = zipInput.files?.[0];

        if (!file) {
            hideUploadSelection();

            return;
        }

        folderInput.value = '';
        showUploadSelection({
            icon: '📦',
            label: `${file.name}（${formatUploadBytes(file.size)}）`,
        });
    });

    folderInput.addEventListener('change', () => {
        const files = folderInput.files;

        if (!files || files.length === 0) {
            hideUploadSelection();

            return;
        }

        zipInput.value = '';
        const summary = getFolderSelectionSummary(files);

        if (summary) {showUploadSelection(summary);}
    });

    clearButton?.addEventListener('click', clearUploadSelection);
}

document.addEventListener('DOMContentLoaded', () => {
    toggleAccessSettings();
    initTooltips();
    bindAdvancedOptionListeners();
    bindResetPackOptionsListener();
    bindUploadSelectionListeners();
});

window.toggleAccessSettings = toggleAccessSettings;
window.updateAdvancedSlowHint = updateAdvancedSlowHint;
window.resetPackOptionsToDefaults = resetPackOptionsToDefaults;
window.clearUploadSelection = clearUploadSelection;
