// ==================== State ====================
let isRecording = false;
let statusInterval = null;

// ==================== Utility Functions ====================

function showToast(message, type = 'info') {
    const toast = document.getElementById('toast');
    toast.textContent = message;
    toast.className = `toast ${type}`;
    toast.classList.remove('hidden');

    setTimeout(() => {
        toast.classList.add('hidden');
    }, 3000);
}

async function apiCall(endpoint, options = {}) {
    try {
        const response = await fetch(endpoint, {
            headers: { 'Content-Type': 'application/json' },
            ...options
        });

        if (!response.ok) {
            const error = await response.json().catch(() => ({ detail: response.statusText }));
            throw new Error(error.detail || 'Request failed');
        }

        return await response.json();
    } catch (error) {
        showToast(error.message, 'error');
        throw error;
    }
}

function updateSliderValue(name) {
    const slider = document.getElementById(`${name}-slider`);
    const display = document.getElementById(`${name}-value`);
    if (slider && display) {
        display.textContent = slider.value;
    }
}

function formatDuration(seconds) {
    if (seconds < 60) {
        return `${seconds.toFixed(1)}s`;
    }
    const mins = Math.floor(seconds / 60);
    const secs = (seconds % 60).toFixed(0);
    return `${mins}:${secs.padStart(2, '0')}`;
}

function formatDate(isoString) {
    const date = new Date(isoString);
    return date.toLocaleString();
}

// ==================== Status Functions ====================

async function refreshStatus() {
    try {
        const data = await apiCall('/api/status');

        if (data.connected) {
            document.getElementById('status-roll').textContent = `${data.head_pose.roll.toFixed(1)}°`;
            document.getElementById('status-pitch').textContent = `${data.head_pose.pitch.toFixed(1)}°`;
            document.getElementById('status-yaw').textContent = `${data.head_pose.yaw.toFixed(1)}°`;

            updateConnectionStatus(true);
        } else {
            updateConnectionStatus(false, data.error);
        }
    } catch (error) {
        updateConnectionStatus(false, error.message);
    }
}

function updateConnectionStatus(connected, error = null) {
    const status = document.getElementById('connection-status');
    const dot = status.querySelector('.dot');
    const text = status.querySelector('.text');

    if (connected) {
        dot.className = 'dot connected';
        text.textContent = 'Connected';
    } else {
        dot.className = 'dot disconnected';
        text.textContent = error ? `Disconnected: ${error}` : 'Disconnected';
    }
}

async function refreshMotorStatus() {
    try {
        const data = await apiCall('/api/motor_status');
        const grid = document.getElementById('motor-grid');

        grid.innerHTML = '';

        for (const [name, info] of Object.entries(data.motors)) {
            const item = document.createElement('div');
            item.className = 'motor-item';
            item.innerHTML = `
                <span class="motor-name">${name.replace(/_/g, ' ')}</span>
                <span class="motor-value">${info.position.toFixed(1)}°</span>
            `;
            grid.appendChild(item);
        }
    } catch (error) {
        console.error('Failed to refresh motor status:', error);
    }
}

// ==================== Movement Functions ====================

async function moveHead() {
    const roll = parseFloat(document.getElementById('roll-slider').value);
    const pitch = parseFloat(document.getElementById('pitch-slider').value);
    const yaw = parseFloat(document.getElementById('yaw-slider').value);
    const duration = parseFloat(document.getElementById('duration-slider').value);

    try {
        await apiCall('/api/move_head', {
            method: 'POST',
            body: JSON.stringify({ roll, pitch, yaw, duration })
        });
        showToast('Head movement executed', 'success');
        setTimeout(refreshStatus, duration * 1000 + 200);
    } catch (error) {
        console.error('Move head failed:', error);
    }
}

async function moveAntennas() {
    const right = parseFloat(document.getElementById('antenna-right-slider').value);
    const left = parseFloat(document.getElementById('antenna-left-slider').value);

    try {
        await apiCall('/api/move_antennas', {
            method: 'POST',
            body: JSON.stringify({ right, left, duration: 0.5 })
        });
        showToast('Antennas moved', 'success');
    } catch (error) {
        console.error('Move antennas failed:', error);
    }
}

async function goToZero() {
    try {
        await apiCall('/api/go_to_zero', { method: 'POST' });
        showToast('Moved to zero position', 'success');

        // Reset sliders
        document.getElementById('roll-slider').value = 0;
        document.getElementById('pitch-slider').value = 0;
        document.getElementById('yaw-slider').value = 0;
        document.getElementById('antenna-right-slider').value = 0;
        document.getElementById('antenna-left-slider').value = 0;

        ['roll', 'pitch', 'yaw', 'antenna-right', 'antenna-left'].forEach(updateSliderValue);

        setTimeout(refreshStatus, 1700);
    } catch (error) {
        console.error('Go to zero failed:', error);
    }
}

async function wakeUp() {
    try {
        showToast('Waking up...', 'info');
        await apiCall('/api/wake_up', { method: 'POST' });
        showToast('Wake up complete', 'success');
        setTimeout(refreshStatus, 500);
    } catch (error) {
        console.error('Wake up failed:', error);
    }
}

async function goToSleep() {
    try {
        showToast('Going to sleep...', 'info');
        await apiCall('/api/go_to_sleep', { method: 'POST' });
        showToast('Sleep complete', 'success');
        setTimeout(refreshStatus, 500);
    } catch (error) {
        console.error('Go to sleep failed:', error);
    }
}

// ==================== Camera Functions ====================

async function captureImage() {
    try {
        const data = await apiCall('/api/camera/save', { method: 'POST' });
        showToast(`Captured: ${data.filename}`, 'success');
        refreshCaptures();
    } catch (error) {
        console.error('Capture failed:', error);
    }
}

async function refreshCaptures() {
    try {
        const data = await apiCall('/api/camera/list');
        const list = document.getElementById('captures-list');

        if (data.captures.length === 0) {
            list.innerHTML = '<p class="empty-message">No captures yet</p>';
            return;
        }

        list.innerHTML = data.captures.map(capture => `
            <div class="file-item">
                <div class="file-info">
                    <span class="file-name">${capture.filename}</span>
                    <span class="file-meta">${capture.size_kb.toFixed(1)} KB - ${formatDate(capture.created)}</span>
                </div>
                <div class="file-actions">
                    <a href="/api/camera/download/${capture.filename}" download class="btn btn-small">Download</a>
                    <button onclick="deleteCapture('${capture.filename}')" class="btn btn-small btn-danger">Delete</button>
                </div>
            </div>
        `).join('');
    } catch (error) {
        console.error('Failed to refresh captures:', error);
    }
}

async function deleteCapture(filename) {
    if (!confirm(`Delete ${filename}?`)) return;

    try {
        await apiCall(`/api/camera/delete/${filename}`, { method: 'DELETE' });
        showToast('Capture deleted', 'success');
        refreshCaptures();
    } catch (error) {
        console.error('Delete failed:', error);
    }
}

// ==================== Audio Functions ====================

async function toggleRecording() {
    const btn = document.getElementById('record-btn');
    const statusSpan = document.getElementById('recording-status');

    if (!isRecording) {
        // Start recording
        try {
            const data = await apiCall('/api/audio/start_recording', { method: 'POST' });
            isRecording = true;
            btn.classList.add('recording');
            btn.querySelector('.record-text').textContent = 'Stop Recording';
            statusSpan.textContent = `Recording @ ${data.samplerate} Hz...`;
            showToast('Recording started', 'success');
        } catch (error) {
            console.error('Start recording failed:', error);
        }
    } else {
        // Stop recording
        try {
            btn.disabled = true;
            btn.querySelector('.record-text').textContent = 'Saving...';

            const data = await apiCall('/api/audio/stop_recording', { method: 'POST' });
            isRecording = false;
            btn.classList.remove('recording');
            btn.querySelector('.record-text').textContent = 'Start Recording';
            btn.disabled = false;
            statusSpan.textContent = '';

            if (data.success) {
                showToast(`Saved: ${data.filename} (${formatDuration(data.duration)})`, 'success');
                refreshRecordings();
            } else {
                showToast(data.message, 'warning');
            }
        } catch (error) {
            console.error('Stop recording failed:', error);
            btn.disabled = false;
            btn.querySelector('.record-text').textContent = 'Start Recording';
        }
    }
}

async function refreshRecordings() {
    try {
        const data = await apiCall('/api/audio/list');
        const list = document.getElementById('recordings-list');

        if (data.recordings.length === 0) {
            list.innerHTML = '<p class="empty-message">No recordings yet</p>';
            return;
        }

        list.innerHTML = data.recordings.map(rec => `
            <div class="file-item">
                <div class="file-info">
                    <span class="file-name">${rec.filename}</span>
                    <span class="file-meta">${formatDuration(rec.duration)} - ${rec.samplerate} Hz - ${rec.size_kb.toFixed(1)} KB</span>
                </div>
                <div class="file-actions">
                    <button onclick="playRecording('${rec.filename}')" class="btn btn-small btn-success">Play</button>
                    <a href="/api/audio/download/${rec.filename}" download class="btn btn-small">Download</a>
                    <button onclick="deleteRecording('${rec.filename}')" class="btn btn-small btn-danger">Delete</button>
                </div>
            </div>
        `).join('');
    } catch (error) {
        console.error('Failed to refresh recordings:', error);
    }
}

async function playRecording(filename) {
    try {
        await apiCall(`/api/audio/play/${filename}`, { method: 'POST' });
        showToast(`Playing: ${filename}`, 'success');
    } catch (error) {
        console.error('Play failed:', error);
    }
}

async function deleteRecording(filename) {
    if (!confirm(`Delete ${filename}?`)) return;

    try {
        await apiCall(`/api/audio/delete/${filename}`, { method: 'DELETE' });
        showToast('Recording deleted', 'success');
        refreshRecordings();
    } catch (error) {
        console.error('Delete failed:', error);
    }
}

// ==================== Rotation Test Functions ====================

async function runRotationTest() {
    const btn = document.getElementById('run-test-btn');
    const resultsDiv = document.getElementById('test-results');

    const rollAngle = parseFloat(document.getElementById('test-roll-slider').value);
    const duration = parseFloat(document.getElementById('test-duration-slider').value);

    try {
        btn.disabled = true;
        btn.textContent = 'Running Test...';
        resultsDiv.classList.add('hidden');

        showToast('Running rotation test...', 'info');

        const data = await apiCall('/api/test/rotation_validation', {
            method: 'POST',
            body: JSON.stringify({ roll_angle: rollAngle, duration })
        });

        // Show results
        resultsDiv.classList.remove('hidden');

        // Update status
        const statusEl = document.getElementById('result-status');
        if (data.success) {
            statusEl.textContent = 'PASSED';
            statusEl.className = 'result-value success';
        } else {
            statusEl.textContent = 'FAILED';
            statusEl.className = 'result-value error';
        }

        // Update values
        document.getElementById('result-expected').textContent =
            data.expected_rotation !== undefined ? `${data.expected_rotation.toFixed(1)}°` : '--';
        document.getElementById('result-computed').textContent =
            data.computed_rotation !== null ? `${data.computed_rotation.toFixed(1)}°` : 'N/A';
        document.getElementById('result-error').textContent =
            data.rotation_error !== undefined ? `${data.rotation_error.toFixed(1)}°` : '--';
        document.getElementById('result-matches').textContent =
            data.num_matches !== undefined ? `${data.num_matches} (${data.num_inliers} inliers)` : '--';

        // Update images
        const zeroFilename = data.steps.find(s => s.step === 'capture_zero')?.filename;
        const rolledFilename = data.steps.find(s => s.step === 'capture_rolled')?.filename;

        if (zeroFilename) {
            document.getElementById('test-image-zero').src = `/api/camera/download/${zeroFilename}`;
        }
        if (rolledFilename) {
            document.getElementById('test-image-rolled').src = `/api/camera/download/${rolledFilename}`;
        }

        // Update steps
        const stepsDiv = document.getElementById('test-steps');
        stepsDiv.innerHTML = '<h4>Test Steps</h4>' + data.steps.map(step => {
            const statusClass = step.status === 'completed' ? 'step-success' :
                               step.status === 'failed' ? 'step-error' : 'step-pending';
            return `
                <div class="step-item ${statusClass}">
                    <span class="step-name">${step.step.replace(/_/g, ' ')}</span>
                    <span class="step-status">${step.status}</span>
                    ${step.error ? `<span class="step-error">${step.error}</span>` : ''}
                </div>
            `;
        }).join('');

        showToast(data.success ? 'Test PASSED!' : 'Test FAILED', data.success ? 'success' : 'error');

        // Refresh captures list to show new images
        refreshCaptures();

    } catch (error) {
        console.error('Rotation test failed:', error);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Run Rotation Test';
    }
}

// ==================== Initialization ====================

function startStatusPolling() {
    refreshStatus();
    refreshMotorStatus();
    statusInterval = setInterval(() => {
        refreshStatus();
        refreshMotorStatus();
    }, 2000);
}

function init() {
    // Initialize slider displays
    ['roll', 'pitch', 'yaw', 'duration', 'antenna-right', 'antenna-left', 'test-roll', 'test-duration'].forEach(updateSliderValue);

    // Start polling
    startStatusPolling();

    // Load file lists
    refreshCaptures();
    refreshRecordings();

    console.log('Reachy Mini Toolbox initialized');
}

// Start on page load
document.addEventListener('DOMContentLoaded', init);
