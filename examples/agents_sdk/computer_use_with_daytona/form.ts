(function () {
  const LABELS = {
    first_name: "First Name",
    last_name: "Last Name",
    email: "Email",
    phone: "Phone",
    date_of_birth: "Date of Birth",
    company: "Company",
    job_title: "Job Title",
    department: "Department",
    experience: "Years of Experience",
    ticket_type: "Ticket Type",
    tshirt_size: "T-Shirt Size",
    dietary: "Dietary Requirements",
    workshops: "Workshops",
    arriving_from: "Arriving From",
    hotel_needed: "Hotel Needed",
    checkin_date: "Check-in Date",
    checkout_date: "Check-out Date",
    room_type: "Room Type",
    referral_source: "Referral Source",
    additional_requests: "Additional Requests",
    terms_accepted: "Terms Accepted",
  };

  // Date validation: YYYY-MM-DD, must be a real calendar date.
  function isValidDate(s: string) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return false;
    var parts = s.split("-");
    var y = parseInt(parts[0], 10);
    var m = parseInt(parts[1], 10);
    var d = parseInt(parts[2], 10);
    var dt = new Date(y, m - 1, d);
    return dt.getFullYear() === y && dt.getMonth() === m - 1 && dt.getDate() === d;
  }

  var dateInputs = document.querySelectorAll<HTMLInputElement>("[data-validate-date]");
  dateInputs.forEach(function (input) {
    input.addEventListener("blur", function () {
      var err = input.nextElementSibling as HTMLElement | null;
      if (input.value && !isValidDate(input.value)) {
        input.classList.add("invalid");
        err.style.display = "block";
      } else {
        input.classList.remove("invalid");
        err.style.display = "none";
      }
    });
  });

  // Toggle hotel detail fields based on the hotel_needed radio.
  var hotelDetails = document.getElementById("hotel-details");
  var hotelRadios = document.querySelectorAll<HTMLInputElement>('input[name="hotel_needed"]');
  function toggleHotelDetails() {
    var checked = document.querySelector<HTMLInputElement>('input[name="hotel_needed"]:checked');
    var show = !checked || checked.value === "Yes";
    hotelDetails.style.display = show ? "" : "none";
    hotelDetails.querySelectorAll<HTMLInputElement | HTMLSelectElement>("input, select").forEach(function (el) {
      if (show) el.setAttribute("required", "");
      else { el.removeAttribute("required"); el.value = ""; }
    });
  }
  hotelRadios.forEach(function (r) { r.addEventListener("change", toggleHotelDetails); });
  toggleHotelDetails();

  // Helper: find or create an error span right after an element.
  function getOrCreateError(el, msg) {
    var next = el.nextElementSibling as HTMLElement | null;
    if (next && next.classList.contains("error")) return next;
    var span = document.createElement("span");
    span.className = "error";
    span.textContent = msg;
    el.parentNode.insertBefore(span, el.nextSibling);
    return span;
  }

  // Clear error styling when the user interacts with a field.
  var form = document.getElementById("registration-form") as HTMLFormElement;
  form.addEventListener("input", function (ev) {
    var t = ev.target as HTMLElement;
    t.classList.remove("invalid");
    var next = t.nextElementSibling as HTMLElement | null;
    if (next && next.classList.contains("error")) next.style.display = "none";
  });
  form.addEventListener("change", function (ev) {
    var t = ev.target as HTMLElement;
    t.classList.remove("invalid");
    var next = t.nextElementSibling as HTMLElement | null;
    if (next && next.classList.contains("error")) next.style.display = "none";
  });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var errors = [];

    // Validate required text / email / tel / select / textarea fields.
    var required = form.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>("input[required], select[required], textarea[required]");
    required.forEach(function (el) {
      // Skip radios here — handled separately below.
      if (el.type === "radio") return;
      if (!el.value.trim()) {
        el.classList.add("invalid");
        var err = getOrCreateError(el, "This field is required.");
        err.style.display = "block";
        errors.push(el);
      }
    });

    // Validate required radio groups (ticket_type, hotel_needed).
    ["ticket_type", "hotel_needed"].forEach(function (name) {
      var radios = form.querySelectorAll<HTMLInputElement>('input[name="' + name + '"]');
      var checked = form.querySelector<HTMLInputElement>('input[name="' + name + '"]:checked');
      if (!checked && radios.length) {
        var group = radios[0].closest(".radio-group");
        var err = getOrCreateError(group, "Please select an option.");
        err.style.display = "block";
        errors.push(group);
      }
    });

    // Validate required checkbox groups (dietary, workshops).
    var checkboxMaximums = { workshops: 2 };
    ["dietary", "workshops"].forEach(function (name) {
      var checked = form.querySelectorAll<HTMLInputElement>('input[name="' + name + '"]:checked');
      var all = form.querySelectorAll<HTMLInputElement>('input[name="' + name + '"]');
      if (!checked.length) {
        if (all.length) {
          var group = all[0].closest(".checkbox-group");
          var err = getOrCreateError(group, "Please select at least one option.");
          err.style.display = "block";
          errors.push(group);
        }
      } else if (checkboxMaximums[name] && checked.length > checkboxMaximums[name]) {
        var group = all[0].closest(".checkbox-group");
        var err = getOrCreateError(group, "Please select at most " + checkboxMaximums[name] + ".");
        err.style.display = "block";
        errors.push(group);
      }
    });

    // Validate terms checkbox.
    var terms = form.querySelector<HTMLInputElement>("#terms");
    if (!terms.checked) {
      var termsField = terms.closest(".terms-field");
      var err = getOrCreateError(termsField, "You must accept the terms to register.");
      err.style.display = "block";
      errors.push(termsField);
    }

    // Validate date fields.
    var hasDateError = false;
    dateInputs.forEach(function (input) {
      var err = input.nextElementSibling as HTMLElement | null;
      if (input.required && input.value && !isValidDate(input.value)) {
        input.classList.add("invalid");
        err.style.display = "block";
        hasDateError = true;
        errors.push(input);
      }
    });

    // Scroll to first error and stop.
    if (errors.length) {
      errors[0].scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }

    var fd = new FormData(this);
    var tbody = document.querySelector("#summary-table tbody");
    tbody.innerHTML = "";

    // Collect multi-value fields.
    var dietary = fd.getAll("dietary");
    var workshops = fd.getAll("workshops");

    // Build summary rows in label order.
    var keys = Object.keys(LABELS);
    for (var i = 0; i < keys.length; i++) {
      var key = keys[i];
      var value;
      if (key === "dietary") {
        value = dietary.length ? dietary.join(", ") : "—";
      } else if (key === "workshops") {
        value = workshops.length ? workshops.join(", ") : "—";
      } else {
        value = fd.get(key) || "—";
      }
      var tr = document.createElement("tr");
      var th = document.createElement("th");
      th.textContent = LABELS[key];
      var td = document.createElement("td");
      td.textContent = value;
      tr.appendChild(th);
      tr.appendChild(td);
      tbody.appendChild(tr);
    }

    this.style.display = "none";
    document.getElementById("success").style.display = "block";
    window.scrollTo(0, 0);
  });
})();
