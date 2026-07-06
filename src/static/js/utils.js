function getFileName(element) {
    const indentSize = 4;
    let path = '';
    let prevIndentLevel = null;

    while (element) {
        const line = element.textContent;
        const index = line.search(/[a-zA-Z0-9_.-]/);
        const indentLevel = index / indentSize;

        // Stop when we reach or go above the top-level directory
        if (indentLevel <= 1) {
            break;
        }

        // Only include directories that are one level above the previous
        if (prevIndentLevel === null || indentLevel === prevIndentLevel - 1) {
            const fileName = line.substring(index).trim();

            path = fileName + path;
            prevIndentLevel = indentLevel;
        }

        element = element.previousElementSibling;
    }

    return path;
}

function toggleFile(element) {
    const patternInput = document.getElementById('pattern');
    const patternFiles = patternInput.value ? patternInput.value.split(',').map((item) => item.trim()) : [];

    const directoryContainer = document.getElementById('directory-structure-container');
    const treeLineElements = Array.from(directoryContainer.children).filter((child) => child.tagName === 'PRE');

    // Skip the first two tree lines (header and repository name)
    if (treeLineElements[0] === element || treeLineElements[1] === element) {
        return;
    }

    element.classList.toggle('line-through');
    element.classList.toggle('text-gray-500');

    const fileName = getFileName(element);
    const fileIndex = patternFiles.indexOf(fileName);

    if (fileIndex !== -1) {
        patternFiles.splice(fileIndex, 1);
    } else {
        patternFiles.push(fileName);
    }

    patternInput.value = patternFiles.join(', ');
}

// Copy functionality
function copyText(className) {
    let textToCopy;

    if (className === 'directory-structure') {
    // For directory structure, get the hidden input value
        const hiddenInput = document.getElementById('directory-structure-content');

        if (!hiddenInput) {return;}
        textToCopy = hiddenInput.value;
    } else {
    // For other elements, get the textarea value
        const textarea = document.querySelector(`.${ className }`);

        if (!textarea) {return;}
        textToCopy = textarea.value;
    }

    const button = document.querySelector(`button[onclick="copyText('${className}')"]`);

    if (!button) {return;}

    // Copy text
    navigator.clipboard.writeText(textToCopy)
        .then(() => {
            // Store original content
            const originalContent = button.innerHTML;

            // Change button content
            button.innerHTML = '已复制';

            // Reset after 1 second
            setTimeout(() => {
                button.innerHTML = originalContent;
            }, 1000);
        })
        .catch((err) => {
            console.error('Failed to copy text:', err);
            const originalContent = button.innerHTML;

            button.innerHTML = '复制失败';
            setTimeout(() => {
                button.innerHTML = originalContent;
            }, 1000);
        });
}

// Helper functions for toggling result blocks
function showLoading() {
    document.getElementById('results-loading').style.display = 'block';
    document.getElementById('results-section').style.display = 'none';
    document.getElementById('results-error').style.display = 'none';
}
function showResults() {
    document.getElementById('results-loading').style.display = 'none';
    document.getElementById('results-section').style.display = 'block';
    document.getElementById('results-error').style.display = 'none';
}
function showError(message, options = {}) {
    document.getElementById('results-loading').style.display = 'none';
    document.getElementById('results-section').style.display = 'none';
    const errorDiv = document.getElementById('results-error');
    const box = document.createElement('div');

    box.className = 'mb-6 p-4 bg-red-50 border border-red-200 rounded-lg text-red-700';

    if (options.title) {
        const title = document.createElement('b');

        title.textContent = options.title;
        box.appendChild(title);
    }

    if (Array.isArray(options.details) && options.details.length > 0) {
        const list = document.createElement('ul');

        options.details.forEach((item) => {
            const listItem = document.createElement('li');

            listItem.textContent = item;
            list.appendChild(listItem);
        });
        box.appendChild(list);
    } else {
        box.appendChild(document.createTextNode(String(message ?? '')));
    }

    errorDiv.replaceChildren(box);
    errorDiv.style.display = 'block';
}

// Helper function to collect form data
function collectFormData(form) {
    const json_data = {};
    const inputText = form.querySelector('[name="input_text"]');
    const token = form.querySelector('[name="token"]');
    const hiddenInput = document.getElementById('max_file_size_kb');
    const includePatterns = form.querySelector('[name="include_patterns"]');
    const ignorePatterns = form.querySelector('[name="ignore_patterns"]');

    if (inputText) {json_data.input_text = inputText.value;}
    if (token) {json_data.token = token.value || null;}
    if (hiddenInput) {json_data.max_file_size = Number(hiddenInput.value);}

    // Legacy fields kept for API backward compatibility
    json_data.pattern_type = 'exclude';
    json_data.pattern = '';

    if (includePatterns) {json_data.include_patterns = includePatterns.value.trim();}
    if (ignorePatterns) {json_data.ignore_patterns = ignorePatterns.value.trim();}

    const outputStyle = form.querySelector('[name="output_style"]:checked');

    json_data.output_style = outputStyle ? outputStyle.value : 'digest';

    const boolFields = [
        ['compress', false],
        ['remove_comments', false],
        ['remove_empty_lines', false],
        ['show_line_numbers', false],
        ['output_parsable', false],
        ['file_summary', true],
        ['directory_structure', true],
    ];

    boolFields.forEach(([name, defaultValue]) => {
        const el = form.querySelector(`[name="${name}"]`);

        json_data[name] = el ? el.checked : defaultValue;
    });

    return json_data;
}

// Helper function to manage button loading state
function setButtonLoadingState(submitButton, isLoading) {
    if (!isLoading) {
        submitButton.disabled = false;
        const original = submitButton.getAttribute('data-original-content')
            || submitButton.getAttribute('data-original-label')
            || '开始打包';

        submitButton.innerHTML = original;
        submitButton.classList.remove('bg-[#ffb14d]');

        return;
    }

    // Store original content if not already stored
    if (!submitButton.getAttribute('data-original-content')) {
        submitButton.setAttribute(
            'data-original-content',
            submitButton.getAttribute('data-original-label') || submitButton.innerHTML,
        );
    }

    submitButton.disabled = true;
    submitButton.innerHTML = `
        <div class="flex items-center justify-center">
            <svg class="animate-spin h-5 w-5 text-gray-900" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
                <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
            </svg>
            <span class="ml-2">正在打包…</span>
        </div>
    `;
    submitButton.classList.add('bg-[#ffb14d]');
}

// Build payload for repack (Git URL or local upload session).
function buildLastIngestPayload(data) {
    const ingestForm = document.getElementById('ingestForm');
    const payload = ingestForm ? collectFormData(ingestForm) : {};

    if (data.repo_url) {
        payload.input_text = data.repo_url;
    }
    if (data.ingest_id) {
        payload.ingest_id = data.ingest_id;
    }
    if (data.pattern_type) {
        payload.pattern_type = data.pattern_type;
    }
    if (data.pattern != null) {
        payload.pattern = data.pattern;
    }
    if (data.default_max_file_size != null) {
        payload.max_file_size = data.default_max_file_size;
    }

    return payload;
}

// Helper function to handle successful response
function handleSuccessfulResponse(data) {
    // Show results section
    showResults();
    showResultTab('content');

    // Store the digest_url for download functionality
    window.currentDigestUrl = data.digest_url;
    window.lastIngestPayload = buildLastIngestPayload(data);

    // Optional Repomix metadata blocks
    renderSecurityAlerts(data.security_alerts);
    renderTopFiles(data.top_files);
    renderFilesList(data.files);

    // Set plain text content for summary, tree, and content
    document.getElementById('result-summary').value = data.summary || '';
    document.getElementById('directory-structure-content').value = data.tree || '';
    document.getElementById('result-content').value = data.content || '';

    // Populate directory structure lines as clickable <pre> elements
    const dirPre = document.getElementById('directory-structure-pre');

    if (dirPre && data.tree) {
        dirPre.innerHTML = '';
        data.tree.split('\n').forEach((line) => {
            const pre = document.createElement('pre');

            pre.setAttribute('name', 'tree-line');
            pre.className = 'cursor-pointer hover:line-through hover:text-gray-500';
            pre.textContent = line;
            pre.onclick = function () { toggleFile(this); };
            dirPre.appendChild(pre);
        });
    }

    // Scroll to results
    document.getElementById('results-section').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function renderSecurityAlerts(alerts) {
    const block = document.getElementById('security-alert-block');
    const list = document.getElementById('security-alert-list');

    if (!block || !list || !Array.isArray(alerts) || alerts.length === 0) {
        if (block) {block.style.display = 'none';}

        return;
    }

    list.replaceChildren();
    alerts.forEach((item) => {
        const li = document.createElement('li');

        li.textContent = String(item);
        list.appendChild(li);
    });
    block.style.display = 'block';
}

function renderTopFiles(topFiles) {
    const block = document.getElementById('top-files-block');
    const list = document.getElementById('top-files-list');

    if (!block || !list || !Array.isArray(topFiles) || topFiles.length === 0) {
        if (block) {block.style.display = 'none';}

        return;
    }

    list.replaceChildren();
    topFiles.forEach((file) => {
        const li = document.createElement('li');
        const path = file.path || file.name || 'unknown';
        const tokens = file.tokens != null ? `${file.tokens} tokens` : (file.chars != null ? `${file.chars} chars` : '');

        li.textContent = tokens ? `${path} — ${tokens}` : path;
        list.appendChild(li);
    });
    block.style.display = 'block';
}

function renderFilesList(files) {
    const container = document.getElementById('files-list-container');
    const emptyHint = document.getElementById('files-tab-empty');
    const repackBtn = document.getElementById('btn-repack');

    if (!container) {return;}

    if (!Array.isArray(files) || files.length === 0) {
        container.replaceChildren();
        if (emptyHint) {emptyHint.style.display = 'block';}
        if (repackBtn) {
            repackBtn.disabled = true;
            repackBtn.classList.add('cursor-not-allowed', 'bg-gray-200', 'text-gray-500', 'border-gray-400');
            repackBtn.classList.remove('bg-[#ffc480]', 'text-gray-900', 'border-gray-900', 'cursor-pointer');
        }

        return;
    }

    if (emptyHint) {emptyHint.style.display = 'none';}

    container.replaceChildren();
    files.forEach((file, index) => {
        const path = file.path || file.name || `file-${index}`;
        const size = file.chars != null ? `${file.chars} chars` : (file.tokens != null ? `${file.tokens} tokens` : '');
        const label = document.createElement('label');

        label.className = 'flex items-center gap-2 py-1 hover:bg-gray-50 rounded px-1 cursor-pointer';

        const checkbox = document.createElement('input');

        checkbox.type = 'checkbox';
        checkbox.className = 'file-select-checkbox';
        checkbox.dataset.path = path;
        checkbox.checked = Boolean(file.selected);

        const pathSpan = document.createElement('span');

        pathSpan.className = 'flex-1 truncate';
        pathSpan.textContent = path;

        label.appendChild(checkbox);
        label.appendChild(pathSpan);

        if (size) {
            const sizeSpan = document.createElement('span');

            sizeSpan.className = 'text-gray-500 text-xs shrink-0';
            sizeSpan.textContent = size;
            label.appendChild(sizeSpan);
        }

        container.appendChild(label);
    });

    if (repackBtn) {
        repackBtn.disabled = false;
        repackBtn.classList.remove('cursor-not-allowed', 'bg-gray-200', 'text-gray-500', 'border-gray-400');
        repackBtn.classList.add('bg-[#ffc480]', 'text-gray-900', 'border-gray-900', 'cursor-pointer');
    }
}

function showResultTab(tabName) {
    const contentPanel = document.getElementById('result-tab-content');
    const filesPanel = document.getElementById('result-tab-files');
    const contentBtn = document.getElementById('tab-btn-content');
    const filesBtn = document.getElementById('tab-btn-files');
    const activeClasses = ['font-bold', 'bg-[#ffc480]', 'border-gray-900', 'text-gray-900'];
    const inactiveClasses = ['font-medium', 'bg-white', 'border-gray-300', 'text-gray-700'];

    if (tabName === 'files') {
        if (contentPanel) {contentPanel.style.display = 'none';}
        if (filesPanel) {filesPanel.style.display = 'block';}
    } else {
        if (contentPanel) {contentPanel.style.display = 'block';}
        if (filesPanel) {filesPanel.style.display = 'none';}
    }

    [contentBtn, filesBtn].forEach((btn) => {
        if (!btn) {return;}
        btn.classList.remove(...activeClasses, ...inactiveClasses);
    });

    if (tabName === 'files' && filesBtn) {
        filesBtn.classList.add(...activeClasses);
        if (contentBtn) {contentBtn.classList.add(...inactiveClasses);}
    } else if (contentBtn) {
        contentBtn.classList.add(...activeClasses);
        if (filesBtn) {filesBtn.classList.add(...inactiveClasses);}
    }
}

function appendPackOptionsToFormData(formData, jsonData) {
    formData.append('max_file_size', String(jsonData.max_file_size));
    formData.append('output_style', jsonData.output_style || 'digest');
    [
        'compress',
        'remove_comments',
        'remove_empty_lines',
        'show_line_numbers',
        'output_parsable',
        'file_summary',
        'directory_structure',
    ].forEach((name) => {
        formData.append(name, jsonData[name] ? 'true' : 'false');
    });
    formData.append('include_patterns', jsonData.include_patterns || '');
    formData.append('ignore_patterns', jsonData.ignore_patterns || '');
}

function handleRepack() {
    const selected = Array.from(document.querySelectorAll('.file-select-checkbox:checked'))
        .map((el) => el.getAttribute('data-path'))
        .filter(Boolean);

    if (selected.length === 0) {
        showError('请至少勾选一个文件。');

        return;
    }

    if (!window.lastIngestPayload) {
        showError('缺少上次打包参数，请重新打包仓库后再试。');

        return;
    }

    showLoading();
    showResultTab('files');

    const payload = {
        ...window.lastIngestPayload,
        selected_files: selected,
    };

    fetch('/api/repack', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
    })
        .then(async (response) => {
            let data;

            try {
                data = await response.json();
            } catch {
                data = {};
            }

            if (!response.ok || data.error) {
                showError(data.error || '重新打包失败，请稍后重试。');

                return;
            }

            handleSuccessfulResponse(data);
        })
        .catch((error) => {
            showError(String(error));
        });
}

function extractApiError(data, response) {
    if (data && data.error) {
        return String(data.error);
    }

    if (data && typeof data.detail === 'string') {
        return data.detail;
    }

    if (data && Array.isArray(data.detail)) {
        return data.detail.map((item) => item.msg || JSON.stringify(item)).join('；');
    }

    if (response && response.status >= 500) {
        return '服务器处理失败，若文件夹很大请改用 ZIP 或缩小范围后重试。';
    }

    return '上传打包失败，请检查文件后重试。';
}

function getUploadLimits() {
    const limits = window.UPLOAD_LIMITS || {};

    return {
        maxFiles: Number(limits.maxFiles) || 10000,
        maxUncompressedMb: Number(limits.maxUncompressedMb) || 100,
    };
}

function validateFolderUpload(files) {
    const { maxFiles, maxUncompressedMb } = getUploadLimits();
    const fileList = Array.from(files || []);
    let totalBytes = 0;

    fileList.forEach((file) => {
        totalBytes += file.size || 0;
    });

    if (fileList.length > maxFiles) {
        return `文件数量超过上限（最多 ${maxFiles} 个，当前 ${fileList.length} 个）。请排除 node_modules、.git、.venv 后重试，或在 .env 中提高 ZIP_MAX_FILES。`;
    }

    const totalMb = totalBytes / (1024 * 1024);

    if (totalMb > maxUncompressedMb) {
        return `上传内容总大小超过 ${maxUncompressedMb} MB 限制（当前 ${totalMb.toFixed(1)} MB）。请删除大文件后重试，或在 .env 中提高 ZIP_MAX_UNCOMPRESSED_MB。`;
    }

    return null;
}

function handleUploadSubmit(event) {
    event.preventDefault();

    const zipInput = document.getElementById('upload_zip');
    const folderInput = document.getElementById('upload_folder');
    const submitButton = document.getElementById('uploadSubmitBtn');
    const ingestForm = document.getElementById('ingestForm');

    if (!zipInput || !folderInput || !submitButton) {return;}

    const slider = document.getElementById('file_size');
    const hiddenInput = document.getElementById('max_file_size_kb');

    if (slider && hiddenInput) {
        hiddenInput.value = logSliderToSize(slider.value);
    }

    const formData = new FormData();

    if (ingestForm) {
        appendPackOptionsToFormData(formData, collectFormData(ingestForm));
    } else {
        formData.append('max_file_size', '50');
        formData.append('output_style', 'digest');
    }

    if (zipInput.files && zipInput.files[0]) {
        formData.append('archive', zipInput.files[0]);
    } else if (folderInput.files && folderInput.files.length > 0) {
        const uploadError = validateFolderUpload(folderInput.files);

        if (uploadError) {
            showError(uploadError);

            return;
        }

        Array.from(folderInput.files).forEach((file) => {
            const relativePath = file.webkitRelativePath || file.name;

            formData.append('files', file, relativePath);
        });
    } else {
        showError('请选择 ZIP 文件或文件夹。');

        return;
    }

    showLoading();
    setButtonLoadingState(submitButton, true);

    fetch('/api/ingest/upload', {
        method: 'POST',
        body: formData,
    })
        .then(async (response) => {
            let data;

            try {
                data = await response.json();
            } catch {
                data = {};
            }
            setButtonLoadingState(submitButton, false);

            if (!response.ok || data.error) {
                showError(extractApiError(data, response));

                return;
            }

            handleSuccessfulResponse(data);
        })
        .catch((error) => {
            setButtonLoadingState(submitButton, false);
            showError(`上传请求失败：${String(error)}。若文件很多，请改用 ZIP 或排除 node_modules/.git 后重试。`);
        });
}

function handleSubmit(event, showLoadingSpinner = false) {
    event.preventDefault();
    const form = event.target || document.getElementById('ingestForm');

    if (!form) {return;}

    // Ensure hidden input is updated before collecting form data
    const slider = document.getElementById('file_size');
    const hiddenInput = document.getElementById('max_file_size_kb');

    if (slider && hiddenInput) {
        hiddenInput.value = logSliderToSize(slider.value);
    }

    if (showLoadingSpinner) {
        showLoading();
    }

    const submitButton = form.querySelector('button[type="submit"]');

    if (!submitButton) {return;}

    const json_data = collectFormData(form);

    if (showLoadingSpinner) {
        setButtonLoadingState(submitButton, true);
    }

    // Submit the form to /api/ingest as JSON
    fetch('/api/ingest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(json_data)
    })
        .then(async (response) => {
            let data;

            try {
                data = await response.json();
            } catch {
                data = {};
            }
            setButtonLoadingState(submitButton, false);

            if (!response.ok) {
                // Show all error details if present
                if (Array.isArray(data.detail)) {
                    showError(null, {
                        title: '校验错误：',
                        details: data.detail.map((d) => d.msg || JSON.stringify(d)),
                    });

                    return;
                }
                // Other errors
                showError(data.error || JSON.stringify(data) || '打包失败，请稍后重试。');

                return;
            }

            // Handle error in data
            if (data.error) {
                showError(data.error);

                return;
            }

            handleSuccessfulResponse(data);
        })
        .catch((error) => {
            setButtonLoadingState(submitButton, false);
            showError(String(error));
        });
}

function copyFullDigest() {
    const directoryStructure = document.getElementById('directory-structure-content').value;
    const filesContent = document.querySelector('.result-text').value;
    const fullDigest = `${directoryStructure}\n\nFiles Content:\n\n${filesContent}`;
    const button = document.querySelector('[onclick="copyFullDigest()"]');
    const originalText = button.innerHTML;

    navigator.clipboard.writeText(fullDigest).then(() => {
        button.innerHTML = `
            <svg class="w-4 h-4 mr-2" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"></path>
            </svg>
            已复制
        `;

        setTimeout(() => {
            button.innerHTML = originalText;
        }, 2000);
    })
        .catch((err) => {
            console.error('Failed to copy text: ', err);
        });
}

function downloadFullDigest() {
    // Check if we have a digest_url
    if (!window.currentDigestUrl) {
        console.error('No digest_url available for download');

        return;
    }

    // Show feedback on the button
    const button = document.querySelector('[onclick="downloadFullDigest()"]');
    const originalText = button.innerHTML;

    button.innerHTML = `
        <svg class="w-4 h-4 mr-2" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"></path>
        </svg>
        下载中…
    `;

    // Create a download link using the digest_url
    const a = document.createElement('a');

    a.href = window.currentDigestUrl;
    a.download = 'digest.txt';
    document.body.appendChild(a);
    a.click();

    // Clean up
    document.body.removeChild(a);

    // Update button to show success
    button.innerHTML = `
        <svg class="w-4 h-4 mr-2" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"></path>
        </svg>
        已下载
    `;

    setTimeout(() => {
        button.innerHTML = originalText;
    }, 2000);
}

// Add the logSliderToSize helper function
function logSliderToSize(position) {
    const maxPosition = 500;
    const maxValue = Math.log(102400); // 100 MB

    const value = Math.exp(maxValue * (position / maxPosition)**1.5);

    return Math.round(value);
}

// Move slider initialization to a separate function
function initializeSlider() {
    const slider = document.getElementById('file_size');
    const sizeValue = document.getElementById('size_value');
    const hiddenInput = document.getElementById('max_file_size_kb');

    if (!slider || !sizeValue || !hiddenInput) {return;}

    function updateSlider() {
        const value = logSliderToSize(slider.value);

        sizeValue.textContent = formatSize(value);
        slider.style.backgroundSize = `${(slider.value / slider.max) * 100}% 100%`;
        hiddenInput.value = value; // Set hidden input to KB value
    }

    // Update on slider change
    slider.addEventListener('input', updateSlider);

    // Initialize slider position
    updateSlider();
}

// Add helper function for formatting size
function formatSize(sizeInKB) {
    if (sizeInKB >= 1024) {
        return `${ Math.round(sizeInKB / 1024) }MB`;
    }

    return `${ Math.round(sizeInKB) }kB`;
}

// Add this new function
function setupGlobalEnterHandler() {
    document.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && !event.target.matches('textarea')) {
            const form = document.getElementById('ingestForm');

            if (form) {
                handleSubmit(new Event('submit'), true);
            }
        }
    });
}

// Add to the DOMContentLoaded event listener
document.addEventListener('DOMContentLoaded', () => {
    initializeSlider();
    setupGlobalEnterHandler();
});


// Make sure these are available globally
window.handleSubmit = handleSubmit;
window.toggleFile = toggleFile;
window.copyText = copyText;
window.copyFullDigest = copyFullDigest;
window.downloadFullDigest = downloadFullDigest;
window.showResultTab = showResultTab;
window.handleRepack = handleRepack;
window.handleUploadSubmit = handleUploadSubmit;
