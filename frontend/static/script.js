
const API_URL = "http://127.0.0.1:8000";

const $ = (id) => document.getElementById(id);

const authScreen = $("authScreen");
const chatApp = $("chatApp");
const authForm = $("authForm");
const loginTab = $("loginTab");
const registerTab = $("registerTab");
const nameGroup = $("nameGroup");
const nameInput = $("nameInput");
const emailInput = $("emailInput");
const passwordInput = $("passwordInput");
const authSubmit = $("authSubmit");
const authError = $("authError");

const searchInput = $("searchInput");
const searchSection = $("searchSection");
const searchResults = $("searchResults");
const chatList = $("chatList");
const requestList = $("requestList");

const messages = $("messages");
const messageForm = $("messageForm");
const messageInput = $("messageInput");
const sendButton = $("sendButton");

let authMode = "login";
let currentUser = null;
let friends = [];
let activeFriend = null;
let socket = null;
let searchTimer = null;
let loadingMessages = false;

// ==================================================
// WEBRTC VOICE + VIDEO CALLING
// ==================================================

let peerConnection = null;
let localStream = null;
let remoteStream = null;
let remoteAudio = null;
let localVideo = null;
let remoteVideo = null;

let callPeerId = null;
let callState = "idle";
let callMediaMode = "audio";
let pendingIceCandidates = [];

let microphoneMuted = false;
let cameraEnabled = true;
let currentCameraFacing = "user";

const rtcConfig = {
    iceServers: [
        { urls: "stun:stun.l.google.com:19302" },
        { urls: "stun:stun1.l.google.com:19302" }
    ]
};

// Send signaling messages through existing WebSocket
function sendCallSignal(type, extra = {}) {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
        alert("Chat connection is not ready.");
        return false;
    }

    if (!callPeerId) return false;

    socket.send(JSON.stringify({
        type,
        receiver_id: Number(callPeerId),
        ...extra
    }));

    return true;
}

async function requestCallNotificationPermission() {
    if (!("Notification" in window)) {
        console.log("Browser notifications are not supported.");
        return;
    }

    if (Notification.permission === "default") {
        try {
            await Notification.requestPermission();
        } catch (error) {
            console.error("Notification permission error:", error);
        }
    }
}

function showIncomingCallNotification(name, mode) {
    if (!("Notification" in window)) return;

    if (Notification.permission !== "granted") return;

    const notification = new Notification(
        `Incoming ${mode === "video" ? "Video" : "Voice"} Call`,
        {
            body: `${name} is calling you on MyChat.`,
            icon: "https://cdn-icons-png.flaticon.com/512/724/724664.png",
            tag: "mychat-incoming-call",
            requireInteraction: true
        }
    );

    notification.onclick = () => {
        window.focus();
        notification.close();

        const modal = document.getElementById("incomingCallModal");
        if (modal) modal.style.display = "flex";
    };
}

// Create call buttons and video interface
function setupCallUI() {
    if ($("voiceCallButton")) return;

    const headerName = $("headerName");

    if (!headerName || !headerName.parentElement) {
        console.error("Chat header not found.");
        return;
    }

    const header = headerName.parentElement.parentElement;

    const controls = document.createElement("div");

    controls.style.cssText = `
        display:flex;
        gap:7px;
        align-items:center;
        margin-left:auto;
        flex-wrap:wrap;
    `;

    const voiceButton = document.createElement("button");
    voiceButton.id = "voiceCallButton";
    voiceButton.textContent = "📞 Voice";
    voiceButton.className = "small-action";
    voiceButton.addEventListener("click", () => startCall("audio"));

    const videoButton = document.createElement("button");
    videoButton.id = "videoCallButton";
    videoButton.textContent = "📹 Video";
    videoButton.className = "small-action";
    videoButton.addEventListener("click", () => startCall("video"));

    const endButton = document.createElement("button");
    endButton.id = "endCallButton";
    endButton.textContent = "End Call";
    endButton.className = "small-action";
    endButton.style.cssText = `
        background:#dc3545;
        color:white;
        display:none;
    `;
    endButton.addEventListener("click", () => endCall(true));

    controls.append(voiceButton, videoButton, endButton);
    header.appendChild(controls);

    // Incoming call modal
    const modal = document.createElement("div");
    modal.id = "incomingCallModal";

    modal.style.cssText = `
        display:none;
        position:fixed;
        inset:0;
        z-index:9999;
        background:rgba(0,0,0,.75);
        align-items:center;
        justify-content:center;
    `;

    modal.innerHTML = `
        <div style="
            background:white;
            color:#222;
            padding:28px;
            border-radius:18px;
            text-align:center;
            width:min(90%,340px);
            box-shadow:0 10px 40px rgba(0,0,0,.25);
        ">
            <h2 id="incomingCallerName">Incoming call</h2>
            <p id="incomingCallDescription">Incoming voice call...</p>

            <div style="
                display:flex;
                gap:12px;
                justify-content:center;
                margin-top:20px;
            ">
                <button id="acceptCallButton" style="
                    background:#16a34a;
                    color:white;
                    padding:12px 18px;
                    border:0;
                    border-radius:10px;
                ">Accept</button>

                <button id="rejectCallButton" style="
                    background:#dc3545;
                    color:white;
                    padding:12px 18px;
                    border:0;
                    border-radius:10px;
                ">Reject</button>
            </div>
        </div>
    `;

    document.body.appendChild(modal);

    $("acceptCallButton").addEventListener("click", acceptCall);
    $("rejectCallButton").addEventListener("click", rejectCall);

    // Active call panel
    const panel = document.createElement("div");

    panel.id = "activeCallPanel";

    panel.style.cssText = `
        display:none;
        position:fixed;
        inset:0;
        z-index:9998;
        background:#111827;
        color:white;
        padding:16px;
        box-sizing:border-box;
        flex-direction:column;
        align-items:center;
        justify-content:center;
        gap:12px;
    `;

    panel.innerHTML = `
        <div id="callPanelStatus" style="
            font-size:18px;
            font-weight:600;
        ">Connecting...</div>

        <div style="
            position:relative;
            width:min(100%,850px);
            height:min(65vh,550px);
            background:#000;
            border-radius:16px;
            overflow:hidden;
        ">
            <video id="remoteVideo"
                autoplay
                playsinline
                style="
                    width:100%;
                    height:100%;
                    object-fit:contain;
                    background:#000;
                "></video>

            <video id="localVideo"
                autoplay
                muted
                playsinline
                style="
                    position:absolute;
                    right:14px;
                    bottom:14px;
                    width:min(30%,180px);
                    aspect-ratio:4/3;
                    object-fit:cover;
                    background:#333;
                    border:2px solid white;
                    border-radius:12px;
                "></video>

            <div id="videoPlaceholder" style="
                position:absolute;
                inset:0;
                display:flex;
                align-items:center;
                justify-content:center;
                color:white;
                font-size:18px;
                pointer-events:none;
            ">Voice call</div>
        </div>

        <div style="
            display:flex;
            gap:10px;
            justify-content:center;
            flex-wrap:wrap;
        ">
            <button id="muteButton" class="small-action">
                🎙️ Mute
            </button>

            <button id="cameraButton" class="small-action">
                📷 Camera Off
            </button>

            <button id="endActiveCallButton" style="
                background:#dc3545;
                color:white;
                padding:12px 20px;
                border:0;
                border-radius:10px;
            ">End Call</button>
        </div>
    `;

    document.body.appendChild(panel);

    localVideo = $("localVideo");
    remoteVideo = $("remoteVideo");

    $("endActiveCallButton").addEventListener(
        "click",
        () => endCall(true)
    );

    $("muteButton").addEventListener("click", toggleMicrophone);
    $("cameraButton").addEventListener("click", toggleCamera);

    remoteAudio = document.createElement("audio");
    remoteAudio.id = "remoteCallAudio";
    remoteAudio.autoplay = true;
    remoteAudio.playsInline = true;

    document.body.appendChild(remoteAudio);
}

function updateCallButtons(inCall) {
    const voiceButton = $("voiceCallButton");
    const videoButton = $("videoCallButton");
    const endButton = $("endCallButton");

    if (voiceButton) {
        voiceButton.style.display = inCall ? "none" : "inline-block";
    }

    if (videoButton) {
        videoButton.style.display = inCall ? "none" : "inline-block";
    }

    if (endButton) {
        endButton.style.display = inCall ? "inline-block" : "none";
    }
}

function showCallPanel() {
    if (!$("activeCallPanel")) return;

    $("activeCallPanel").style.display = "flex";

    $("videoPlaceholder").style.display =
        callMediaMode === "video" ? "none" : "flex";

    $("videoPlaceholder").textContent =
        callMediaMode === "video" ? "" : "Voice call";

    $("callPanelStatus").textContent =
        callState === "calling" ? "Calling..." : "Connecting...";
}

function hideCallPanel() {
    if ($("activeCallPanel")) {
        $("activeCallPanel").style.display = "none";
    }
}

function updateCallStatus(text) {
    if ($("callPanelStatus")) {
        $("callPanelStatus").textContent = text;
    }

    if ($("headerStatus")) {
        $("headerStatus").textContent = text;
    }
}

// Create WebRTC connection
async function createPeerConnection() {
    peerConnection = new RTCPeerConnection(rtcConfig);

    remoteStream = new MediaStream();

    peerConnection.onicecandidate = (event) => {
        if (event.candidate && callPeerId) {
            sendCallSignal("ice_candidate", {
                candidate: event.candidate.toJSON()
            });
        }
    };

    peerConnection.ontrack = (event) => {
        const incomingStream = event.streams[0];

        if (incomingStream) {
            incomingStream.getTracks().forEach(track => {
                if (!remoteStream.getTracks().some(t => t.id === track.id)) {
                    remoteStream.addTrack(track);
                }
            });
        } else {
            remoteStream.addTrack(event.track);
        }

        if (remoteVideo) {
            remoteVideo.srcObject = remoteStream;
            remoteVideo.play().catch(console.error);
        }

        if (remoteAudio) {
            remoteAudio.srcObject = remoteStream;
            remoteAudio.play().catch(console.error);
        }
    };

    peerConnection.onconnectionstatechange = () => {
        if (!peerConnection) return;

        const state = peerConnection.connectionState;

        console.log("WebRTC connection:", state);

        if (state === "connected") {
            callState = "connected";
            updateCallStatus(
                callMediaMode === "video"
                    ? "Video call connected"
                    : "Voice call connected"
            );
        }

        if (state === "failed") {
            alert("Call connection failed. A TURN server may be needed.");
            endCall(true);
        }

        if (state === "closed") {
            console.log("Call connection closed.");
        }
    };

    peerConnection.oniceconnectionstatechange = () => {
        console.log(
            "ICE connection:",
            peerConnection?.iceConnectionState
        );
    };

    if (localStream) {
        localStream.getTracks().forEach(track => {
            peerConnection.addTrack(track, localStream);
        });
    }

    return peerConnection;
}

// Request microphone and optionally camera
async function getCallMedia(mode) {
    const constraints = {
        audio: true,
        video: mode === "video"
            ? {
                facingMode: currentCameraFacing,
                width: { ideal: 1280 },
                height: { ideal: 720 }
            }
            : false
    };

    return await navigator.mediaDevices.getUserMedia(constraints);
}

// Start voice or video call
async function startCall(mode = "audio") {
    if (!activeFriend) {
        alert("Select a friend first.");
        return;
    }

    if (callState !== "idle") {
        alert("A call is already active.");
        return;
    }

    if (!navigator.mediaDevices?.getUserMedia) {
        alert("Camera and microphone require localhost or HTTPS.");
        return;
    }

    if (!socket || socket.readyState !== WebSocket.OPEN) {
        alert("Chat connection is not ready.");
        return;
    }

    try {
        callPeerId = Number(activeFriend.id);
        callMediaMode = mode;
        callState = "calling";

        microphoneMuted = false;
        cameraEnabled = mode === "video";

        updateCallButtons(true);
        showCallPanel();
        updateCallStatus("Requesting permission...");

        localStream = await getCallMedia(mode);

        if (localVideo && mode === "video") {
            localVideo.srcObject = localStream;
            await localVideo.play().catch(console.error);
        }

        await createPeerConnection();

        const offer = await peerConnection.createOffer();

        await peerConnection.setLocalDescription(offer);

        const sent = sendCallSignal("call_offer", {
            sdp: peerConnection.localDescription
        });

        if (!sent) {
            throw new Error("Could not send call request.");
        }

        updateCallStatus("Calling...");

    } catch (error) {
        console.error("Could not start call:", error);

        alert("Could not start call: " + error.message);

        cleanupCall();
    }
}

// Accept incoming call
async function acceptCall() {
    if (callState !== "incoming") return;

    try {
        $("incomingCallModal").style.display = "none";

        updateCallStatus("Requesting permission...");

        localStream = await getCallMedia(callMediaMode);

        if (localVideo && callMediaMode === "video") {
            localVideo.srcObject = localStream;
            await localVideo.play().catch(console.error);
        }

        showCallPanel();

        await createPeerConnection();

        await peerConnection.setRemoteDescription(
            new RTCSessionDescription(window.incomingCallOffer)
        );

        for (const candidate of pendingIceCandidates) {
            await peerConnection.addIceCandidate(
                new RTCIceCandidate(candidate)
            );
        }

        pendingIceCandidates = [];

        const answer = await peerConnection.createAnswer();

        await peerConnection.setLocalDescription(answer);

        const sent = sendCallSignal("call_answer", {
            sdp: peerConnection.localDescription
        });

        if (!sent) {
            throw new Error("Could not send call answer.");
        }

        callState = "connected";
        updateCallButtons(true);
        updateCallStatus("Connecting...");

    } catch (error) {
        console.error("Could not accept call:", error);

        alert("Could not accept call: " + error.message);

        sendCallSignal("call_end", {
            reason: "Could not accept call"
        });

        cleanupCall();
    }
}

// Reject incoming call
function rejectCall() {
    if (callPeerId) {
        sendCallSignal("call_reject", {
            reason: "Call rejected"
        });
    }

    cleanupCall();
}

// Handle incoming WebSocket call events
async function handleCallSignal(message) {
    const type = message.type;

    if (type === "call_offer") {
        if (callState !== "idle") {
            const incomingPeer = Number(message.from_user_id);

            const oldPeer = callPeerId;

            callPeerId = incomingPeer;

            sendCallSignal("call_reject", {
                reason: "User is busy"
            });

            callPeerId = oldPeer;

            return;
        }

        callPeerId = Number(message.from_user_id);

        window.incomingCallOffer = message.sdp;

        // Detect video from the incoming SDP
        callMediaMode =
            message.sdp?.sdp?.includes("m=video")
                ? "video"
                : "audio";

        callState = "incoming";

        pendingIceCandidates = [];

        microphoneMuted = false;
        cameraEnabled = callMediaMode === "video";

        $("incomingCallerName").textContent =
            `${message.from_name || "Friend"} is calling`;

        $("incomingCallDescription").textContent =
            callMediaMode === "video"
                ? "Incoming video call..."
                : "Incoming voice call...";

        $("incomingCallModal").style.display = "flex";
        showIncomingCallNotification(
    message.from_name || "Friend",
    callMediaMode
);
        updateCallButtons(true);

        return;
    }

    if (Number(message.from_user_id) !== Number(callPeerId)) {
        return;
    }

    if (type === "call_answer") {
        if (!peerConnection) return;

        await peerConnection.setRemoteDescription(
            new RTCSessionDescription(message.sdp)
        );

        for (const candidate of pendingIceCandidates) {
            await peerConnection.addIceCandidate(
                new RTCIceCandidate(candidate)
            );
        }

        pendingIceCandidates = [];

        callState = "connected";

        updateCallStatus("Connecting...");

        return;
    }

    if (type === "ice_candidate") {
        if (!message.candidate) return;

        if (peerConnection?.remoteDescription) {
            await peerConnection.addIceCandidate(
                new RTCIceCandidate(message.candidate)
            );
        } else {
            pendingIceCandidates.push(message.candidate);
        }

        return;
    }

    if (type === "call_reject") {
        alert("Your call was rejected.");
        cleanupCall();
        return;
    }

    if (type === "call_end") {
        alert("Call ended.");
        cleanupCall();
        return;
    }

    if (type === "call_busy") {
        alert("Friend is busy.");
        cleanupCall();
        return;
    }

    if (type === "call_unavailable") {
        alert("Friend is offline.");
        cleanupCall();
        return;
    }

    if (type === "call_error") {
        alert(message.error || "Call error");
        cleanupCall();
    }
}

// Microphone mute/unmute
function toggleMicrophone() {
    if (!localStream) return;

    const audioTracks = localStream.getAudioTracks();

    if (!audioTracks.length) return;

    microphoneMuted = !microphoneMuted;

    audioTracks.forEach(track => {
        track.enabled = !microphoneMuted;
    });

    $("muteButton").textContent =
        microphoneMuted ? "🔇 Unmute" : "🎙️ Mute";
}

// Camera on/off
function toggleCamera() {
    if (!localStream) return;

    const videoTracks = localStream.getVideoTracks();

    if (!videoTracks.length) {
        alert("This is a voice-only call.");
        return;
    }

    cameraEnabled = !cameraEnabled;

    videoTracks.forEach(track => {
        track.enabled = cameraEnabled;
    });

    $("cameraButton").textContent =
        cameraEnabled ? "📷 Camera Off" : "📷 Camera On";
}

// End call
function endCall(notifyPeer = true) {
    if (notifyPeer && callPeerId && callState !== "idle") {
        sendCallSignal("call_end", {
            reason: "Call ended"
        });
    }

    cleanupCall();
}

// Clean up all call resources
function cleanupCall() {
    if (peerConnection) {
        peerConnection.onicecandidate = null;
        peerConnection.ontrack = null;
        peerConnection.onconnectionstatechange = null;

        peerConnection.close();
        peerConnection = null;
    }

    if (localStream) {
        localStream.getTracks().forEach(track => track.stop());
        localStream = null;
    }

    if (remoteStream) {
        remoteStream.getTracks().forEach(track => track.stop());
        remoteStream = null;
    }

    if (remoteAudio) {
        remoteAudio.srcObject = null;
    }

    if (localVideo) {
        localVideo.srcObject = null;
    }

    if (remoteVideo) {
        remoteVideo.srcObject = null;
    }

    if ($("incomingCallModal")) {
        $("incomingCallModal").style.display = "none";
    }

    hideCallPanel();

    callPeerId = null;
    callState = "idle";
    callMediaMode = "audio";

    microphoneMuted = false;
    cameraEnabled = true;

    pendingIceCandidates = [];

    window.incomingCallOffer = null;

    if ($("muteButton")) {
        $("muteButton").textContent = "🎙️ Mute";
    }

    if ($("cameraButton")) {
        $("cameraButton").textContent = "📷 Camera Off";
    }

    updateCallButtons(false);

    if (activeFriend && $("headerStatus")) {
        $("headerStatus").textContent =
            activeFriend.email || "Friend";
    }
}

// ==================================================
// API
// ==================================================

function getToken() {
    return localStorage.getItem("mychat_token");
}

async function apiRequest(path, options = {}) {
    const headers = { ...(options.headers || {}) };

    if (getToken()) {
        headers.Authorization = `Bearer ${getToken()}`;
    }

    if (options.body) {
        headers["Content-Type"] = "application/json";
    }

    const response = await fetch(API_URL + path, {
        ...options,
        headers
    });

    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
        const detail = data.detail;

        throw new Error(
            typeof detail === "string"
                ? detail
                : `Request failed (${response.status})`
        );
    }

    return data;
}

// ===============================
// FILE ATTACHMENT FEATURE
// ===============================

const attachmentInput = document.getElementById("attachmentInput");
const attachButton = document.getElementById("attachButton");
const uploadStatus = document.getElementById("uploadStatus");

const MAX_ATTACHMENT_SIZE = 10 * 1024 * 1024;

const ALLOWED_EXTENSIONS = [
    "jpg", "jpeg", "png", "webp",
    "pdf", "txt", "doc", "docx"
];

attachButton?.addEventListener("click", () => {
    if (!activeFriend) {
        alert("Select a friend first.");
        return;
    }

    attachmentInput.click();
});

attachmentInput?.addEventListener("change", async () => {
    const file = attachmentInput.files?.[0];

    if (!file) return;

    const extension = file.name.split(".").pop().toLowerCase();

    if (!ALLOWED_EXTENSIONS.includes(extension)) {
        alert("This file type is not supported.");
        attachmentInput.value = "";
        return;
    }

    if (file.size > MAX_ATTACHMENT_SIZE) {
        alert("Maximum file size is 10 MB.");
        attachmentInput.value = "";
        return;
    }

    if (!activeFriend) {
        alert("Select a friend first.");
        attachmentInput.value = "";
        return;
    }

    const friendId = activeFriend.id;

    try {
        attachButton.disabled = true;
        uploadStatus.textContent = "Uploading file...";

        const formData = new FormData();
        formData.append("file", file);

        const response = await fetch(
            `${API_URL}/messages/${friendId}/attachments`,
            {
                method: "POST",
                headers: {
                    Authorization: `Bearer ${getToken()}`
                },
                body: formData
            }
        );

        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
            throw new Error(
                typeof data.detail === "string"
                    ? data.detail
                    : `Upload failed (${response.status})`
            );
        }

        uploadStatus.textContent = "File uploaded successfully.";

        if (
            activeFriend &&
            Number(activeFriend.id) === Number(friendId)
        ) {
            await loadAttachments(friendId);
        }

    } catch (error) {
        console.error("Attachment upload error:", error);
        uploadStatus.textContent = error.message || "Upload failed.";
    } finally {
        attachButton.disabled = !activeFriend;
        attachmentInput.value = "";

        setTimeout(() => {
            if (uploadStatus) uploadStatus.textContent = "";
        }, 4000);
    }
});


// Load attachments for selected friend
async function loadAttachments(friendId) {
    try {
        const attachments = await apiRequest(
            `/messages/${friendId}/attachments`
        );

        const container = document.getElementById("messages");

        if (!container) return;

        // Remove previously rendered attachment messages
        container.querySelectorAll(".attachment-message").forEach(
            element => element.remove()
        );

        attachments.forEach(attachment => {
            renderAttachment(attachment);
        });

    } catch (error) {
        console.error("Could not load attachments:", error);
    }
}


// Render one attachment safely
function renderAttachment(attachment) {
    const container = document.getElementById("messages");

    if (!container) return;

    const wrapper = document.createElement("div");
    wrapper.className = "attachment-message";

    const filename = document.createElement("span");
    filename.textContent = `📎 ${attachment.filename}`;

    const downloadButton = document.createElement("button");
    downloadButton.type = "button";
    downloadButton.textContent = "Download";

    downloadButton.addEventListener("click", async () => {
        try {
            downloadButton.disabled = true;
            downloadButton.textContent = "Loading...";

            const result = await apiRequest(
                `/attachments/${attachment.id}/download`
            );

            const link = document.createElement("a");
            link.href = result.download_url;
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            link.download = attachment.filename;
            link.click();

        } catch (error) {
            alert(error.message || "Download failed.");
        } finally {
            downloadButton.disabled = false;
            downloadButton.textContent = "Download";
        }
    });

    wrapper.appendChild(filename);
    wrapper.appendChild(downloadButton);
    container.appendChild(wrapper);
}

// ==================================================
// AUTH
// ==================================================

function setAuthMode(mode) {
    authMode = mode;

    loginTab.classList.toggle("active", mode === "login");
    registerTab.classList.toggle("active", mode === "register");
    nameGroup.classList.toggle("hidden", mode !== "register");

    nameInput.required = mode === "register";

    authSubmit.textContent =
        mode === "login" ? "Login to MyChat" : "Create Account";

    authError.textContent = "";
}

loginTab.addEventListener("click", () => setAuthMode("login"));
registerTab.addEventListener("click", () => setAuthMode("register"));

authForm.addEventListener("submit", async (event) => {
    event.preventDefault();

    authError.textContent = "";
    authSubmit.disabled = true;
    authSubmit.textContent = "Please wait...";

    const email = emailInput.value.trim();
    const password = passwordInput.value;

    const endpoint = authMode === "login"
        ? "/auth/login"
        : "/auth/register";

    const payload = authMode === "login"
        ? { email, password }
        : {
            name: nameInput.value.trim(),
            email,
            password
        };

    try {
        const response = await fetch(API_URL + endpoint, {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify(payload)
        });

        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
            throw new Error(
                typeof data.detail === "string"
                    ? data.detail
                    : "Authentication failed"
            );
        }

        if (authMode === "register") {
            alert("Account created! Please log in.");
            setAuthMode("login");
            passwordInput.value = "";
            return;
        }

        if (!data.access_token) {
            throw new Error("Access token missing from server response.");
        }

        localStorage.setItem("mychat_token", data.access_token);

        await initializeApp();

    } catch (error) {
        authError.textContent = error.message;

    } finally {
        authSubmit.disabled = false;

        authSubmit.textContent =
            authMode === "login" ? "Login to MyChat" : "Create Account";
    }
});

// ==================================================
// INITIALIZE APP
// ==================================================

async function initializeApp() {
    try {
        currentUser = await apiRequest("/users/me");

        authScreen.classList.add("hidden");
        chatApp.classList.remove("hidden");
        setupCallUI();
        if (attachButton) attachButton.disabled = true;
        requestCallNotificationPermission();

        $("myName").textContent = currentUser.name;

        $("myAvatar").textContent =
            (currentUser.name || "U").charAt(0).toUpperCase();

        await loadFriends();
        await loadFriendRequests();

        connectWebSocket();

    } catch (error) {
        console.error("App initialization failed:", error);

        localStorage.removeItem("mychat_token");

        currentUser = null;

        chatApp.classList.add("hidden");
        authScreen.classList.remove("hidden");

        authError.textContent =
            "Session expired or server unavailable. Please log in again.";
    }
}

// ==================================================
// FRIENDS
// ==================================================

async function loadFriends() {
    try {
        const data = await apiRequest("/friends");

        friends = Array.isArray(data) ? data : [];

        chatList.innerHTML = "";

        if (!friends.length) {
            const empty = document.createElement("p");

            empty.className = "muted empty-small";
            empty.textContent =
                "No friends yet. Search and add friends!";

            chatList.appendChild(empty);

            activeFriend = null;

            clearChat("No friends yet. Search for someone to chat.");

            return;
        }

        friends.forEach(friend => {
            const item = document.createElement("div");

            item.className = "chat-item";
            item.dataset.friendId = friend.id;

            const avatar = document.createElement("div");

            avatar.className = "avatar";
            avatar.textContent =
                (friend.name || "?").charAt(0).toUpperCase();

            const info = document.createElement("div");
            info.className = "chat-info";

            const name = document.createElement("h4");
            name.textContent = friend.name || "User";

            const preview = document.createElement("p");
            preview.textContent = friend.email || "Friend";

            info.append(name, preview);
            item.append(avatar, info);

            item.addEventListener("click", () => {
                selectChat(friend.id);
            });

            chatList.appendChild(item);
        });

        const currentFriendStillExists = activeFriend &&
            friends.some(friend =>
                Number(friend.id) === Number(activeFriend.id)
            );

        if (!currentFriendStillExists) {
            await selectChat(friends[0].id);
        }

    } catch (error) {
        console.error("Could not load friends:", error);

        chatList.textContent =
            "Could not load friends. Please refresh.";
    }
}

// ==================================================
// CLEAR CHAT
// ==================================================

function clearChat(message) {
    messages.innerHTML = "";

    const welcome = document.createElement("div");
    welcome.className = "welcome-panel";

    const logo = document.createElement("div");
    logo.className = "welcome-logo";
    logo.textContent = "M";

    const heading = document.createElement("h2");
    heading.textContent = "MyChat";

    const description = document.createElement("p");
    description.textContent = message;

    welcome.append(logo, heading, description);

    messages.appendChild(welcome);

    $("headerName").textContent = "MyChat";
    $("headerAvatar").textContent = "M";
    $("headerStatus").textContent = "Select a friend to chat";

    messageInput.disabled = true;
    sendButton.disabled = true;
}

// ==================================================
// SELECT CHAT
// ==================================================

async function selectChat(friendId) {
    const friend = friends.find(item =>
        Number(item.id) === Number(friendId)
    );

    if (!friend) return;

    activeFriend = friend;

    document.querySelectorAll(".chat-item").forEach(item => {
        item.classList.toggle(
            "active",
            Number(item.dataset.friendId) === Number(friendId)
        );
    });

    $("headerName").textContent = friend.name;

    $("headerAvatar").textContent =
        (friend.name || "?").charAt(0).toUpperCase();

    $("headerStatus").textContent = friend.email || "Friend";

    messageInput.disabled = false;
    sendButton.disabled = false;

    if (attachButton) {
        attachButton.disabled = false;
    }

    chatApp.classList.add("mobile-chat-open");

    await loadMessageHistory(friend.id);
    await loadAttachments(friend.id);
}


// ==================================================
// MESSAGE HISTORY
// ==================================================

let messageHistoryRequestId = 0;

async function loadMessageHistory(friendId) {
    const requestId = ++messageHistoryRequestId;

    messages.innerHTML = "";

    try {
        const history = await apiRequest(`/messages/${friendId}`);

        // Ignore an old response if the user switched chats
        if (
            requestId !== messageHistoryRequestId ||
            !activeFriend ||
            Number(activeFriend.id) !== Number(friendId)
        ) {
            return;
        }

        if (!Array.isArray(history) || !history.length) {
            addDateDivider("Today");
            addSystemMessage("Start your conversation!");
            return;
        }

        history.forEach(message => {
            const type =
                Number(message.sender_id) === Number(currentUser.id)
                    ? "sent"
                    : "received";

            addMessageToScreen(
                message.content,
                type,
                formatTime(message.created_at)
            );
        });

        scrollToBottom();

    } catch (error) {
        if (requestId !== messageHistoryRequestId) return;

        console.error("Could not load messages:", error);
        addSystemMessage("Could not load message history.");
    }
}
// ==================================================
// USER SEARCH
// ==================================================

searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);

    const query = searchInput.value.trim();

    if (!query) {
        searchSection.classList.add("hidden");
        searchResults.innerHTML = "";
        return;
    }

    searchSection.classList.remove("hidden");

    searchResults.innerHTML =
        "<p class='muted'>Searching...</p>";

    searchTimer = setTimeout(() => {
        searchUsers(query);
    }, 350);
});

$("closeSearchButton").addEventListener("click", () => {
    searchInput.value = "";

    searchSection.classList.add("hidden");
    searchResults.innerHTML = "";
});

async function searchUsers(query) {
    try {
        const data = await apiRequest(
            `/users/search?q=${encodeURIComponent(query)}`
        );

        const results = Array.isArray(data)
            ? data
            : (data.users || data.results || []);

        searchResults.innerHTML = "";

        if (!results.length) {
            searchResults.innerHTML =
                "<p class='muted empty-small'>No users found.</p>";

            return;
        }

        results.forEach(person => {
            if (Number(person.id) === Number(currentUser.id)) {
                return;
            }

            const alreadyFriend = friends.some(friend =>
                Number(friend.id) === Number(person.id)
            );

            const item = document.createElement("div");
            item.className = "result-item";

            const avatar = document.createElement("div");
            avatar.className = "avatar";

            avatar.textContent =
                (person.name || "?").charAt(0).toUpperCase();

            const info = document.createElement("div");
            info.className = "result-info";

            const name = document.createElement("h4");
            name.textContent = person.name || "User";

            const email = document.createElement("p");
            email.textContent = person.email || "";

            info.append(name, email);

            const button = document.createElement("button");
            button.className = "small-action";

            if (alreadyFriend) {
                button.textContent = "Friends";
                button.disabled = true;

            } else {
                button.textContent = "Add Friend";

                button.addEventListener("click", async () => {
                    button.disabled = true;
                    button.textContent = "Sending...";

                    try {
                        await apiRequest(
                            `/friends/request/${person.id}`,
                            { method: "POST" }
                        );

                        button.textContent = "Request Sent";
                        button.classList.add("secondary");

                    } catch (error) {
                        button.disabled = false;
                        button.textContent = "Add Friend";

                        alert(error.message);
                    }
                });
            }

            item.append(avatar, info, button);

            searchResults.appendChild(item);
        });

        if (!searchResults.children.length) {
            searchResults.innerHTML =
                "<p class='muted'>No other users found.</p>";
        }

    } catch (error) {
        console.error("User search failed:", error);

        searchResults.textContent =
            "Search failed: " + error.message;
    }
}

// ==================================================
// FRIEND REQUESTS
// ==================================================

$("refreshRequestsButton").addEventListener(
    "click",
    loadFriendRequests
);

async function loadFriendRequests() {
    requestList.innerHTML =
        "<p class='muted'>Loading requests...</p>";

    try {
        const data = await apiRequest("/friends/requests");

        const requests = Array.isArray(data)
            ? data
            : (data.requests || data.items || []);

        requestList.innerHTML = "";

        if (!requests.length) {
            requestList.innerHTML =
                "<p class='muted empty-small'>No pending requests.</p>";

            return;
        }

        requests.forEach(request => {
            const sender = request.sender ||
                request.from_user ||
                request.user ||
                {};

            const senderId =
                request.sender_id ??
                request.user_id ??
                sender.id;

            const senderName =
                request.sender_name ||
                request.name ||
                sender.name ||
                `User ${senderId || ""}`;

            const requestId =
                request.id ??
                request.request_id ??
                request.friend_request_id ??
                request.friendRequestId;

            const item = document.createElement("div");
            item.className = "request-item";

            const avatar = document.createElement("div");
            avatar.className = "avatar";

            avatar.textContent =
                senderName.charAt(0).toUpperCase();

            const info = document.createElement("div");
            info.className = "request-info";

            const name = document.createElement("h4");
            name.textContent = senderName;

            const detail = document.createElement("p");
            detail.textContent = "Wants to connect";

            info.append(name, detail);

            const button = document.createElement("button");
            button.className = "small-action";
            button.textContent = "Accept";

            button.addEventListener("click", async () => {
                if (requestId == null) {
                    alert("Request ID missing. Please check backend response.");
                    return;
                }

                button.disabled = true;
                button.textContent = "Accepting...";

                try {
                    await apiRequest(
                        `/friends/requests/${requestId}/accept`,
                        { method: "POST" }
                    );

                    alert("Friend request accepted!");

                    await loadFriends();
                    await loadFriendRequests();

                } catch (error) {
                    console.error("Accept request failed:", error);

                    button.disabled = false;
                    button.textContent = "Accept";

                    alert(error.message);
                }
            });

            item.append(avatar, info, button);

            requestList.appendChild(item);
        });

    } catch (error) {
        console.error("Could not load friend requests:", error);

        requestList.textContent =
            "Could not load requests: " + error.message;
    }
}

// ==================================================
// WEBSOCKET
// ==================================================

function connectWebSocket() {
    if (socket) {
        socket.onclose = null;
        socket.close();
    }

    const token = getToken();

    if (!token) return;

    const wsProtocol =
        location.protocol === "https:" ? "wss:" : "ws:";

    const wsUrl =
        `${wsProtocol}//127.0.0.1:8000/ws?token=${encodeURIComponent(token)}`;

    socket = new WebSocket(wsUrl);

    socket.onopen = () => {
        console.log("MyChat WebSocket connected");

        $("connectionStatus").textContent = "Connected";

        $("connectionStatus").className =
            "connection-status connected";
    };

    socket.onmessage = async (event) => {
        // IMPORTANT: Parse the incoming JSON first
        let message;

        try {
            message = JSON.parse(event.data);
        } catch (error) {
            console.error("Invalid WebSocket message:", event.data);
            return;
        }

// Handle incoming file attachment notifications
if (message.type === "attachment") {
    const senderId = Number(message.sender_id);
    const receiverId = Number(message.receiver_id);

    if (activeFriend) {
        const belongsToActiveChat =
            (
                senderId === Number(currentUser.id) &&
                receiverId === Number(activeFriend.id)
            ) ||
            (
                senderId === Number(activeFriend.id) &&
                receiverId === Number(currentUser.id)
            );

        if (belongsToActiveChat) {
            await loadAttachments(activeFriend.id);
        }
    }

    updateFriendPreview({
        sender_id: senderId,
        receiver_id: receiverId,
        content: "📎 File attachment"
    });

    return;
}
        // Handle call signaling
        if (message.type) {
            if (message.type === "call_ringing") {
                updateCallStatus("Ringing...");
                return;
            }

            try {
                await handleCallSignal(message);

            } catch (error) {
                console.error("Call signaling failed:", error);

                alert("Call error: " + error.message);

                cleanupCall();
            }

            return;
        }

        if (message.error) {
            console.error("Chat error:", message.error);
            alert(message.error);
            return;
        }

        if (!activeFriend) return;

        const senderId = Number(message.sender_id);
        const receiverId = Number(message.receiver_id);

        const belongsToActiveChat =
            (
                senderId === Number(currentUser.id) &&
                receiverId === Number(activeFriend.id)
            ) ||
            (
                senderId === Number(activeFriend.id) &&
                receiverId === Number(currentUser.id)
            );

        if (!belongsToActiveChat) {
            updateFriendPreview(message);
            return;
        }

        const type =
            senderId === Number(currentUser.id)
                ? "sent"
                : "received";

        addMessageToScreen(
            message.content,
            type,
            formatTime(message.created_at)
        );

        updateFriendPreview(message);

        scrollToBottom();
    };

    socket.onclose = () => {
        console.log("MyChat WebSocket disconnected");

        $("connectionStatus").textContent = "Disconnected";

        $("connectionStatus").className =
            "connection-status disconnected";
    };

    socket.onerror = (error) => {
        console.error("WebSocket error:", error);
    };
}

// ==================================================
// SEND MESSAGE
// ==================================================

messageForm.addEventListener("submit", (event) => {
    event.preventDefault();

    const content = messageInput.value.trim();

    if (!content || !activeFriend) return;

    if (!socket || socket.readyState !== WebSocket.OPEN) {
        alert("Chat connection is not ready. Please wait.");
        return;
    }

    if (content.length > 5000) {
        alert("Message must be 5000 characters or less.");
        return;
    }

    socket.send(JSON.stringify({
        receiver_id: activeFriend.id,
        content: content
    }));

    messageInput.value = "";
});

// ==================================================
// MESSAGE UI
// ==================================================

function addMessageToScreen(text, type, time) {
    const message = document.createElement("div");
    message.className = "message " + type;

    const bubble = document.createElement("div");
    bubble.className = "bubble";

    const content = document.createElement("p");
    content.textContent = text;

    const timestamp = document.createElement("small");
    timestamp.textContent = time || "";

    bubble.append(content, timestamp);

    message.appendChild(bubble);

    messages.appendChild(message);
}

function addDateDivider(text) {
    const divider = document.createElement("div");
    divider.className = "date-divider";

    const label = document.createElement("span");
    label.textContent = text;

    divider.appendChild(label);

    messages.appendChild(divider);
}

function addSystemMessage(text) {
    const item = document.createElement("div");
    item.className = "date-divider";

    const label = document.createElement("span");
    label.textContent = text;

    item.appendChild(label);

    messages.appendChild(item);
}

// ==================================================
// TIME
// ==================================================

function formatTime(value) {
    if (!value) return "";

    const date = new Date(value);

    if (Number.isNaN(date.getTime())) {
        return "";
    }

    return date.toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit"
    });
}

// ==================================================
// SCROLL
// ==================================================

function scrollToBottom() {
    messages.scrollTop = messages.scrollHeight;
}

// ==================================================
// FRIEND PREVIEW
// ==================================================

function updateFriendPreview(message) {
    const senderId = Number(message.sender_id);

    const friendId =
        senderId === Number(currentUser.id)
            ? Number(message.receiver_id)
            : senderId;

    const item = document.querySelector(
        `.chat-item[data-friend-id="${friendId}"]`
    );

    if (!item) return;

    const preview = item.querySelector(".chat-info p");

    if (preview) {
        preview.textContent = message.content;
    }
}

// ==================================================
// THEME
// ==================================================

$("themeButton").addEventListener("click", () => {
    document.body.classList.toggle("dark");

    localStorage.setItem(
        "mychat_theme",
        document.body.classList.contains("dark")
            ? "dark"
            : "light"
    );
});

if (localStorage.getItem("mychat_theme") === "dark") {
    document.body.classList.add("dark");
}

// ==================================================
// LOGOUT
// ==================================================

$("logoutButton").addEventListener("click", logout);

function logout() {
    if (callState !== "idle") {
        endCall(true);
    }

    if (socket) {
        socket.onclose = null;
        socket.close();
        socket = null;
    }

    localStorage.removeItem("mychat_token");

    currentUser = null;
    friends = [];
    activeFriend = null;

    chatApp.classList.add("hidden");
    chatApp.classList.remove("mobile-chat-open");

    authScreen.classList.remove("hidden");

    emailInput.value = "";
    passwordInput.value = "";

    authError.textContent = "";
}

// ==================================================
// MOBILE
// ==================================================

$("backButton").addEventListener("click", () => {
    chatApp.classList.remove("mobile-chat-open");
});

// ==================================================
// RESTORE SESSION
// ==================================================

(async function restoreSession() {
    if (getToken()) {
        await initializeApp();
    }
})();
