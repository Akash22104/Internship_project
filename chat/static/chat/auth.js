const video = document.getElementById("face-video");
const canvas = document.getElementById("face-canvas");
const startCamera = document.getElementById("start-camera");
const captureFace = document.getElementById("capture-face");
const faceImage = document.getElementById("face-image");
const faceSubmit = document.getElementById("face-submit");
const cameraStatus = document.getElementById("camera-status");
const faceError = document.getElementById("face-error");
let cameraStream;

function setCameraMessage(message) {
  if (cameraStatus) cameraStatus.textContent = message;
}

async function enableCamera() {
  if (!navigator.mediaDevices?.getUserMedia) {
    setCameraMessage("Camera access is unavailable in this browser.");
    return;
  }
  try {
    cameraStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" } });
    video.srcObject = cameraStream;
    startCamera.textContent = "Camera enabled";
    startCamera.disabled = true;
    if (captureFace) captureFace.disabled = false;
    if (faceSubmit) faceSubmit.disabled = false;
    setCameraMessage("Center your face and use good lighting.");
  } catch {
    setCameraMessage("Camera permission was not granted.");
  }
}

function captureFrame() {
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  canvas.getContext("2d").drawImage(video, 0, 0);
  return canvas.toDataURL("image/jpeg", 0.86);
}

startCamera?.addEventListener("click", enableCamera);
captureFace?.addEventListener("click", () => {
  faceImage.value = captureFrame();
  setCameraMessage("Face captured. You can create your account.");
});

document.querySelectorAll("[data-auth-tab]").forEach((tab) => {
  tab.addEventListener("click", () => {
    const selected = tab.dataset.authTab;
    document.querySelectorAll("[data-auth-tab]").forEach((item) => item.classList.toggle("active", item.dataset.authTab === selected));
    document.querySelectorAll("[data-auth-panel]").forEach((panel) => panel.classList.toggle("hidden", panel.dataset.authPanel !== selected));
  });
});

document.getElementById("face-login-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  faceError.classList.add("hidden");
  if (faceImage && !faceImage.value) {
    faceImage.value = captureFrame();
  }
  const body = new URLSearchParams({
    username: event.currentTarget.elements.username.value,
    password: event.currentTarget.elements.password.value,
    face_image: faceImage?.value || captureFrame(),
  });
  const response = await fetch("/accounts/face-login/", {
    method: "POST",
    headers: { "X-CSRFToken": event.currentTarget.elements.csrfmiddlewaretoken.value },
    body,
  });
  const result = await response.json();
  if (response.ok) {
    window.location.href = result.redirect;
  } else {
    faceError.textContent = result.error || "Face login failed.";
    faceError.classList.remove("hidden");
  }
});

window.addEventListener("pagehide", () => cameraStream?.getTracks().forEach((track) => track.stop()));