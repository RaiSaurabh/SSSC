const form = document.getElementById("admit-card-form");
const rollNumberInput = document.getElementById("roll_number");
const dateOfBirthInput = document.getElementById("date_of_birth");
const submitButton = document.getElementById("download-button");
const buttonLabel = document.getElementById("button-label");
const spinner = document.getElementById("button-spinner");
const errorBanner = document.getElementById("error-banner");
const errorMessage = document.getElementById("error-message");
const successBanner = document.getElementById("success-banner");
const successMessage = document.getElementById("success-message");

function setLoading(isLoading) {
  submitButton.disabled = isLoading;
  spinner.classList.toggle("hidden", !isLoading);
  buttonLabel.textContent = isLoading ? "Opening Admit Card..." : "Load Admit Card";
}

function showBanner(type, message) {
  errorBanner.classList.add("hidden");
  successBanner.classList.add("hidden");

  if (type === "error") {
    errorMessage.textContent = message;
    errorBanner.classList.remove("hidden");
  }

  if (type === "success") {
    successMessage.textContent = message;
    successBanner.classList.remove("hidden");
  }
}

function validateInputs(rollNumber, dateOfBirth) {
  const normalizedRollNumber = rollNumber.trim().toUpperCase().replace(/\s+/g, "");

  if (!normalizedRollNumber) {
    return "Roll number is required.";
  }

  if (!/^[A-Z0-9-]{6,20}$/.test(normalizedRollNumber)) {
    return "Enter a valid roll number with 6-20 letters, numbers, or hyphens.";
  }

  if (!dateOfBirth) {
    return "Date of birth is required.";
  }

  return null;
}

async function loadAdmitCard(event) {
  event.preventDefault();

  const rollNumber = rollNumberInput.value;
  const dateOfBirth = dateOfBirthInput.value;
  const validationError = validateInputs(rollNumber, dateOfBirth);

  if (validationError) {
    showBanner("error", validationError);
    return;
  }

  setLoading(true);
  showBanner(null, "");

  try {
    const params = new URLSearchParams({
      roll_number: rollNumber.trim().toUpperCase().replace(/\s+/g, ""),
      date_of_birth: dateOfBirth,
    });
    window.location.href = `/admit-card/view?${params.toString()}`;
  } catch (_error) {
    showBanner("error", "Network error while contacting the admit card service.");
    setLoading(false);
  } finally {
    window.setTimeout(() => setLoading(false), 1200);
  }
}

form.addEventListener("submit", loadAdmitCard);
