document.addEventListener('DOMContentLoaded', () => {
    const urlInput = document.getElementById('input_text');
    const form = document.getElementById('ingestForm');

    if (urlInput && urlInput.value.trim() && form) {
        const submitEvent = new SubmitEvent('submit', {
            cancelable: true,
            bubbles: true,
        });

        Object.defineProperty(submitEvent, 'target', {
            value: form,
            enumerable: true,
        });
        handleSubmit(submitEvent, true);
    }
});
