/* Camera forms for Face ID: sign-in, enrollment on the login page, signup, and setup.
 *
 * Each <form data-camera> holds its own video/canvas/status/buttons, marked with data-camera-*
 * attributes, so several camera forms can share one page. One camera stream is shared by all.
 *   data-face-ajax="<url>"  -> submitted with fetch; the JSON reply redirects or shows an error
 *   (no data-face-ajax)     -> submitted as a normal form, capturing a frame first if needed
 */
const MAX_CAPTURE_WIDTH = 960;
let cameraStream;

function cameraParts(form) {
  return {
    video: form.querySelector("[data-camera-video]"),
    canvas: form.querySelector("[data-camera-canvas]"),
    status: form.querySelector("[data-camera-status]"),
    start: form.querySelector("[data-camera-start]"),
    capture: form.querySelector("[data-camera-capture]"),
    submit: form.querySelector("[data-camera-submit]"),
    image: form.querySelector('input[name="face_image"]'),
    error: form.querySelector("[data-camera-error]"),
  };
}

function setStatus(parts, message) {
  if (parts.status) parts.status.textContent = message;
}

function showError(parts, message) {
  if (!parts.error) return setStatus(parts, message);
  parts.error.textContent = message;
  parts.error.classList.remove("hidden");
}

function markCameraReady(parts) {
  parts.start.textContent = "Camera enabled";
  parts.start.disabled = true;
  if (parts.capture) parts.capture.disabled = false;
  if (parts.submit) parts.submit.disabled = false;
  setStatus(parts, "Center your face and use good lighting.");
}

async function attachCamera(parts) {
  parts.video.srcObject = cameraStream;
  await parts.video.play().catch(() => {});
  markCameraReady(parts);
}

async function enableCamera(parts) {
  if (!navigator.mediaDevices?.getUserMedia) {
    setStatus(parts, "Camera access is unavailable in this browser. Use http://localhost or HTTPS.");
    return;
  }
  try {
    cameraStream ??= await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" } });
    await attachCamera(parts);
  } catch {
    setStatus(parts, "Camera permission was not granted.");
  }
}

// Returns "" until the camera is actually delivering frames (a 0x0 frame is not a photo).
function captureFrame(parts) {
  const { video, canvas } = parts;
  if (!video?.videoWidth || !video?.videoHeight) return "";
  // Face matching needs no more than ~960px; smaller uploads stay under the request limit.
  const scale = Math.min(1, MAX_CAPTURE_WIDTH / video.videoWidth);
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.9);
}

async function submitWithFetch(form, parts, url) {
  const frame = captureFrame(parts);
  if (!frame) {
    showError(parts, "Enable the camera and wait for the video to appear.");
    return;
  }
  const body = new URLSearchParams(new FormData(form));
  body.set("face_image", frame);

  const label = parts.submit.textContent;
  parts.submit.disabled = true;
  parts.submit.textContent = parts.submit.dataset.busyLabel || "Checking your face…";
  try {
    const response = await fetch(url, {
      method: "POST",
      headers: { "X-CSRFToken": form.elements.csrfmiddlewaretoken.value },
      body,
    });
    const result = await response.json().catch(() => ({}));
    if (response.ok) {
      window.location.href = result.redirect || "/";
      return;
    }
    showError(parts, result.error || "Face ID failed. Please try again.");
  } catch {
    showError(parts, "Face ID failed. Check your connection and try again.");
  } finally {
    parts.submit.disabled = false;
    parts.submit.textContent = label;
  }
}

document.querySelectorAll("form[data-camera]").forEach((form) => {
  const parts = cameraParts(form);
  parts.start?.addEventListener("click", () => enableCamera(parts));

  parts.capture?.addEventListener("click", () => {
    const frame = captureFrame(parts);
    if (!frame) {
      setStatus(parts, "The camera isn't ready yet. Wait a moment and try again.");
      return;
    }
    parts.image.value = frame;
    setStatus(parts, "Face captured. Capture again to retake it.");
  });

  form.addEventListener("submit", (event) => {
    parts.error?.classList.add("hidden");
    if (form.dataset.faceAjax) {
      event.preventDefault();
      void submitWithFetch(form, parts, form.dataset.faceAjax);
      return;
    }
    if (parts.image.value) return;
    const frame = captureFrame(parts);
    if (!frame) {
      event.preventDefault();
      setStatus(parts, "Enable the camera and capture your face first.");
      return;
    }
    parts.image.value = frame;
  });
});

/* ---------- Login page tabs ---------- */

const glider = document.querySelector(".auth-tab-glider");

function moveGlider() {
  const active = document.querySelector(".auth-tabs .auth-tab.active");
  if (!glider || !active) return;
  glider.style.left = `${active.offsetLeft}px`;
  glider.style.width = `${active.offsetWidth}px`;
}

function selectTab(selected) {
  document.querySelectorAll("[data-auth-tab]").forEach((item) => item.classList.toggle("active", item.dataset.authTab === selected));
  document.querySelectorAll("[data-auth-panel]").forEach((panel) => {
    const visible = panel.dataset.authPanel === selected;
    panel.classList.toggle("hidden", !visible);
    // Reuse a camera that is already on, so switching tabs doesn't ask for it again.
    if (visible && cameraStream && panel.matches("form[data-camera]")) void attachCamera(cameraParts(panel));
  });
  moveGlider();
}

document.querySelectorAll("[data-auth-tab]").forEach((tab) => {
  tab.addEventListener("click", () => selectTab(tab.dataset.authTab));
});
if (location.hash === "#enroll" && document.querySelector('[data-auth-panel="enroll"]')) selectTab("enroll");
moveGlider();
window.addEventListener("resize", moveGlider);

window.addEventListener("pagehide", () => cameraStream?.getTracks().forEach((track) => track.stop()));
