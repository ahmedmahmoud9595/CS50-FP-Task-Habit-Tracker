// Global safeFetch wrapper
async function safeFetch(url, options = {}) {
  const res = await fetch(url, options);

  if (!res.ok) {
    console.error("Fetch failed:", res.status, res.statusText);
    throw new Error(`HTTP ${res.status}`);
  }

  try {
    return await res.json();
  } catch {
    return res;
  }
}

/* -------------------------
   Global Variables
   ------------------------- */

// shorthand for document.querySelector
const $ = (sel) => document.querySelector(sel);
// shorthand for document.querySelectorAll
const $$ = (sel) => Array.from(document.querySelectorAll(sel));
// add task modal
const addModal = document.getElementById("addModal");
const closeAddModalBtn = document.getElementById("closeAddModal");
const addForm = document.getElementById("addForm");
// edit task modal
const editModal = document.getElementById("editModal");
const closeEditModalBtn = document.getElementById("closeEditModal");
const editForm = document.getElementById("editForm");
// title error message (add/edit)
const titleInput = document.getElementById("addTitle");
const errorMessage = document.getElementById("errorMessage");
const titleEditInput = document.getElementById("editTitle");
const errorEditMessage = document.getElementById("errorEditMessage");

/* -------------------------
   Helper utilities
   ------------------------- */

// Capitalize first letter
function capitalizeFirstLetter(val) {
  if (!val) return "";
  return String(val).charAt(0).toUpperCase() + String(val).slice(1);
}

// // Today is min date entry in datepicker
// let today = new Date().toISOString().split("T")[0];
// document.getElementsByName("due_date")[0].setAttribute("min", today);
// document.getElementById("editDueDate").setAttribute("min", today);

// Remove all children of a list safely
function clearList(ul) {
  if (!ul) return;
  while (ul.firstChild) ul.removeChild(ul.firstChild);
}

// Create a DOM <li> for a task/habit in Today list
function makeListItem(task) {
  const li = document.createElement("li");
  li.classList.add("taskRow");
  li.dataset.id = task.id;
  li.dataset.seriesId = task.series_id || "";

  priorityColor(task.priority, li);

  // checkbox
  const cb = document.createElement("input");
  cb.type = "checkbox";
  cb.classList.add("completeCheckbox");
  cb.checked = !!task.is_completed;

  // title
  const title = document.createElement("span");
  title.className = "title";
  title.textContent = capitalizeFirstLetter(task.title);

  // // priority inline
  // const priority = document.createElement("span");
  // priority.className = "priority";
  // priority.textContent = `(${capitalizeFirstLetter(task.priority)})`;

  // notes inline
  const notes = document.createElement("span");
  notes.className = "notes";
  notes.textContent = task.notes
    ? `📝 ${capitalizeFirstLetter(task.notes)}`
    : `📝 ${""}`;

  // edit/delete buttons
  const editBtn = document.createElement("button");
  editBtn.className = "editBtn";
  editBtn.textContent = "✏️";

  const deleteBtn = document.createElement("button");
  deleteBtn.className = "deleteBtn";
  deleteBtn.textContent = "🗑️";

  // assemble
  li.appendChild(cb);
  li.appendChild(title);
  // li.appendChild(priority);
  li.appendChild(notes);

  // add repeat only for habits
  if (task.repeat && task.repeat !== "none") {
    const repeatSpan = document.createElement("span");
    repeatSpan.className = "repeat";
    repeatSpan.textContent = `${capitalizeFirstLetter(task.repeat)}`;
    li.appendChild(repeatSpan);
  }

  li.appendChild(editBtn);
  li.appendChild(deleteBtn);

  return li;
}

// Replace Today lists from server JSON
async function refreshTodayFromServer() {
  try {
    // const resp = await safeFetch("/refresh");
    // if (!resp.ok) throw new Error("Refresh failed");
    // const data = await resp.json();
    const data = await safeFetch("/refresh");

    const ulTasks = document.getElementById("tasksList");
    const ulHabits = document.getElementById("habitsList");
    const ulCompleted = document.getElementById("completedToday");

    // clear existing lists
    clearList(ulTasks);
    clearList(ulHabits);
    clearList(ulCompleted);

    // populate tasks
    if (data.tasks_today.length === 0) {
      const li = document.createElement("li");
      li.textContent = "No tasks for today 🎉";
      ulTasks.appendChild(li);
    } else {
      for (const t of data.tasks_today) {
        ulTasks.appendChild(makeListItem(t));
      }
    }

    // populate habits
    if (data.habits_today.length === 0) {
      const li = document.createElement("li");
      li.textContent = "No habits for today";
      ulHabits.appendChild(li);
    } else {
      for (const h of data.habits_today) {
        ulHabits.appendChild(makeListItem(h));
      }
    }

    // completed today
    if (data.completed_today.length === 0) {
      const li = document.createElement("li");
      li.textContent = "No completed items yet";
      ulCompleted.appendChild(li);
    } else {
      for (const c of data.completed_today) {
        const li = document.createElement("li");
        li.className = "completedRow";
        li.dataset.id = c.id;
        li.innerHTML = `<input type="checkbox" class="completeCheckbox" checked>
                        <span class="title">${capitalizeFirstLetter(
                          c.title
                        )}</span>
                        <span class="meta">⌛ ${new Date(
                          c.completed_at
                        ).toLocaleTimeString()}</span>`;
        ulCompleted.appendChild(li);
      }
    }
  } catch (err) {
    console.error("refreshTodayFromServer error:", err);
  }
}

// Close modal (add/edit) [reusable]
function closeModal() {
  // hide overlay
  if (addModal) addModal.style.display = "none";
  // hide editModal
  if (editModal) editModal.style.display = "none";
  // clear error messages in add form
  if (errorMessage) {
    errorMessage.textContent = "";
  }
  // clear error messages in edit form
  if (errorEditMessage) {
    errorEditMessage.textContent = "";
  }
}

/* -------------------------
   Event handlers & AJAX
   ------------------------- */

// Open addModal when add task button clicked
if (document.querySelector(".addBtn")) {
  document.querySelector(".addBtn").addEventListener("click", () => {
    addModal.style.display = "flex";
    titleInput.focus();
  });
}

// Add task form submit
if (addForm) {
  addForm.addEventListener("submit", async (e) => {
    e.preventDefault();

    const addTaskBtn = document.getElementById("addTaskBtn");
    addTaskBtn.disabled = true;
    addTaskBtn.textContent = "Adding...";

    try {
      // Construct payload
      const formData = new FormData(addForm);
      const data = Object.fromEntries(formData.entries());

      // Basic validation
      if (!data.title || data.title.trim() === "") {
        errorMessage.textContent = "Title cannot be empty or just spaces.";
        titleInput.value = "";
        titleInput.focus();
        titleInput.classList.add("input-error");
        return;
      }

      errorMessage.textContent = "";
      titleInput.classList.remove("input-error");

      // safeFetch already:
      // - adds tz_offset
      // - throws on HTTP errors
      // - returns parsed JSON
      const result = await safeFetch("/add", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });

      // Backend-level failure (400/500 handled above, but defensive)
      if (!result.success) {
        alert("Add failed: " + (result.error || "Unknown error"));
        return;
      }

      const task = result.task;

      // Keep UI consistent with backend logic
      await refreshTodayFromServer();

      // UI cleanup
      closeModal();
      addForm.reset();
      resetAddCounters();
    } catch (err) {
      console.error("Add task failed:", err);
      alert("Something went wrong while adding the task.");
    } finally {
      // Always restore button state
      addTaskBtn.disabled = false;
      addTaskBtn.textContent = "Add Task";
    }
  });
}

// Delete button (delegation)
document.addEventListener("click", async (e) => {
  const del = e.target.closest(".deleteBtn");
  if (!del) return;
  // handle both normal row and rowModal
  const li = del.closest("li.taskRow");
  const id = li ? li.dataset.id : del.dataset.id; // fallback for modal buttons

  if (!id) return; // safety

  if (!confirm("Delete this task?")) return;

  // close modal if open
  // document.querySelector(".rowModal.active")?.remove();
  const rowModal = document.querySelector(".rowModal.active");
  if (rowModal) {
    rowModal.classList.remove("active");
    setTimeout(() => rowModal.remove(), 200);
  }

  const resp = await fetch(`/delete/${id}`, { method: "DELETE" });
  if (resp.ok) {
    // Detect current page (based on <body data-page="...">)
    const page = document.body.dataset.page
      ? document.body.dataset.page.toLowerCase()
      : "";

    if (page === "today" && typeof refreshTodayFromServer === "function") {
      // Refresh the full list for today's view
      await refreshTodayFromServer();
    } else {
      // Simply remove the deleted item from the DOM
      li.remove();
    }
  } else {
    alert("Delete failed");
  }
});

// Open edit modal (delegation)
document.addEventListener("click", (e) => {
  const btn = e.target.closest(".editBtn");
  if (!btn) return;
  // handle both normal row and rowModal
  const li = btn.closest("li.taskRow");
  const id = li ? li.dataset.id : btn.dataset.id; // fallback for modal buttons

  if (!id) return; // safety

  // close modal if open
  // document.querySelector(".rowModal.active")?.remove();
  const rowModal = document.querySelector(".rowModal.active");
  if (rowModal) {
    rowModal.classList.remove("active");
    setTimeout(() => rowModal.remove(), 200);
  }

  // fetch task and populate edit modal
  fetch(`/task/${id}`)
    .then((res) => {
      if (!res.ok) throw new Error(`Failed to fetch task: ${res.status}`);
      return res.json();
    })
    .then((task) => {
      // fill form
      document.getElementById("taskId").value = task.id;
      document.getElementById("editTitle").value = task.title;
      document.getElementById("editPriority").value = task.priority;
      document.getElementById("editDueDate").value = task.due_date;
      document.getElementById("editRepeat").value = task.repeat;
      document.getElementById("editNotes").value = task.notes || "";
      document.getElementById("editSeriesId").value = task.series_id || "";

      // editForm input counter for title and notes
      const editTitle = document.getElementById("editTitle");
      const editNotes = document.getElementById("editNotes");
      const editTitleCount = document.getElementById("editTitleCount");
      const editNotesCount = document.getElementById("editNotesCount");

      if (editTitle && editTitleCount)
        editTitleCount.textContent = `${editTitle.value.length} / ${editTitle.maxLength}`;
      if (editNotes && editNotesCount)
        editNotesCount.textContent = `${editNotes.value.length} / ${editNotes.maxLength}`;

      // show edit modal
      editModal.style.display = "flex";

      // set initial focus for accessiblity
      titleEditInput.focus();
    })
    .catch((err) => {
      console.error(err);
      alert("Could not load task for editing");
    });
});

// Edit form submit
if (editForm) {
  editForm.addEventListener("submit", async (e) => {
    e.preventDefault();

    const id = document.getElementById("taskId").value;

    const data = {
      title: document.getElementById("editTitle").value,
      priority: document.getElementById("editPriority").value,
      due_date: document.getElementById("editDueDate").value || null,
      repeat: document.getElementById("editRepeat").value,
      notes: document.getElementById("editNotes").value,
      series_id: document.getElementById("editSeriesId").value || undefined,
    };

    // validation
    if (!data.title || data.title.trim() === "") {
      errorEditMessage.textContent = "Title cannot be empty or just spaces";
      titleEditInput.value = "";
      titleEditInput.focus();
      titleEditInput.classList.add("input-error");
      return;
    }

    errorEditMessage.textContent = "";
    titleEditInput.classList.remove("input-error");

    try {
      // safeFetch returns parsed JSON
      const result = await safeFetch(`/task/${id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });

      // logical failure (backend returned JSON error)
      if (!result.success) {
        alert("Update failed: " + (result.error || "Unknown error"));
        return;
      }

      // const updatedTask = result.data; // if you want to use it later

      // keep UI consistent with server
      await refreshTodayFromServer();

      closeModal();
    } catch (err) {
      console.error("Edit task failed:", err);
      alert("Update failed");
    }
  });
}

// Mark complete/uncomplete (delegation)
document.addEventListener("change", async (e) => {
  const cb = e.target.closest(".completeCheckbox");
  if (!cb) return;

  const li = cb.closest("li");
  if (!li || !li.dataset.id) return;

  const id = li.dataset.id;
  cb.disabled = true;

  try {
    const payload = await safeFetch(`/complete/${id}`, {
      method: "PUT",
    });

    if (!payload.success) {
      cb.checked = !cb.checked;
      alert("Failed to update completion");
      return;
    }

    await refreshTodayFromServer();
  } catch (err) {
    console.error("Toggle complete failed:", err);
    cb.checked = !cb.checked;
    alert("Failed to update completion");
  } finally {
    cb.disabled = false;
  }
});

/* -------------------------
   Close Conditions
   ------------------------- */

// close add modal via close button (x)
if (closeAddModalBtn) {
  closeAddModalBtn.addEventListener("click", () => {
    closeModal();
    addForm.reset();
    resetAddCounters();
  });
}

// close if clicked outside addModal
if (addModal) {
  addModal.addEventListener("click", (e) => {
    if (e.target === addModal) {
      closeModal();
      addForm.reset();
      resetAddCounters();
    }
  });
}

// close on ESC key (addModal & editModal)
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    const rowModal = document.querySelector(".rowModal.active");
    // only close if modal is visible
    if (addModal && addModal.style.display !== "none") {
      closeModal();
      addForm.reset();
      resetAddCounters();
    } else if (editModal && editModal.style.display !== "none") {
      closeModal();
    } else if (rowModal && rowModal.style.display !== "none") {
      rowModal.classList.remove("active");
      setTimeout(() => rowModal.remove(), 200);
    }
  }
});

// close edit modal via close button (x)
if (closeEditModalBtn) {
  closeEditModalBtn.addEventListener("click", (e) => {
    e.preventDefault();
    closeModal();
  });
}

// close if clicked outside editModal
if (editModal) {
  editModal.addEventListener("click", (e) => {
    if (e.target === editModal) {
      closeModal();
    }
  });
}

/* -------------------------
   Error Message Remove
   ------------------------- */

// remove error message (task title)
if (titleInput) {
  titleInput.addEventListener("input", () => {
    if (titleInput.value.trim() !== "") {
      errorMessage.textContent = "";
      titleInput.classList.remove("input-error");
    }
  });
}

// remove error message (edit task title)
if (titleEditInput) {
  titleEditInput.addEventListener("input", () => {
    if (titleEditInput.value.trim() !== "") {
      errorEditMessage.textContent = "";
      titleEditInput.classList.remove("input-error");
    }
  });
}

// Date-change detection (auto-refresh without manual reload)

// Keep track of last seen local date (YYYY-MM-DD)
let lastSeenDate = new Date().toISOString().slice(0, 10);

// If the page is left open across midnight, we want to auto-refresh lists.
// Check every mintue and also when window gains focus.
function checkDateAndRefresh() {
  const todayIso = new Date().toISOString().slice(0, 10);
  console.log("checkDateAndRefresh: lastSeen", lastSeenDate, "now", todayIso);

  if (todayIso !== lastSeenDate) {
    lastSeenDate = todayIso;
    // fetch server, which will run generation and return updated lists
    console.log("date changed, calling refreshTodayFromServer()");
    refreshTodayFromServer();
  }
}

// check every minute
setInterval(checkDateAndRefresh, 60_000);

// also refresh when tab/window gets focus
window.addEventListener("focus", checkDateAndRefresh);
// initial refresh to ensure UI uses server-side generated data
document.addEventListener("DOMContentLoaded", refreshTodayFromServer);

// color tasks according to priority
function priorityColor(val, change) {
  if (val === "low") {
    return change.classList.add("greenBorder");
  } else if (val === "medium") {
    return change.classList.add("yellowBorder");
  } else if (val === "high") {
    return change.classList.add("redBorder");
  } else {
    return "";
  }
}

// addForm input counter for title and notes
const counters = [
  { input: "addTitle", label: "addTitleCount" },
  { input: "addNotes", label: "addNotesCount" },
  { input: "editTitle", label: "editTitleCount" },
  { input: "editNotes", label: "editNotesCount" },
];

counters.forEach(({ input, label }) => {
  const field = document.getElementById(input);
  const counter = document.getElementById(label);
  if (field && counter) {
    const updateCounter = () => {
      counter.textContent = `${field.value.length} / ${field.maxLength}`;
    };
    field.addEventListener("input", updateCounter);
    updateCounter(); // initialize on load
  }
});

// reset counters function
function resetAddCounters() {
  const addTitle = document.getElementById("addTitle");
  const addNotes = document.getElementById("addNotes");
  const addTitleCount = document.getElementById("addTitleCount");
  const addNotesCount = document.getElementById("addNotesCount");

  if (addTitle && addTitleCount)
    addTitleCount.textContent = `0 / ${addTitle.maxLength}`;
  if (addNotes && addNotesCount)
    addNotesCount.textContent = `0 / ${addNotes.maxLength}`;
}

// =====================
// Register Page
// =====================
const regUsername = document.getElementById("regUsername");
const regPassword = document.getElementById("regPassword");
const regConfirmation = document.getElementById("regConfirmation");

if (regUsername && regPassword && regConfirmation) {
  const regUsernameCount = document.getElementById("regUsernameCount");
  const regPasswordCount = document.getElementById("regPasswordCount");
  const regConfirmationCount = document.getElementById("regConfirmationCount");

  // Username counter
  regUsername.addEventListener("input", () => {
    const len = regUsername.value.length;
    // regUsernameCount.textContent = `${len} / 30`;
    if (len > 0 && len < 6) regUsernameCount.style.color = "red";
    else if (len > 30) regUsernameCount.style.color = "orange";
    else regUsernameCount.style.color = "gray";
  });

  // Password length counter
  regPassword.addEventListener("input", () => {
    const len = regPassword.value.length;
    // regPasswordCount.textContent = `${len} / 64`;
    if (len > 0 && len < 8) regPasswordCount.style.color = "red";
    else if (len > 60) regPasswordCount.style.color = "orange";
    else regPasswordCount.style.color = "gray";
  });

  // Confirmatioin length counter
  regConfirmation.addEventListener("input", () => {
    const len = regConfirmation.value.length;
    // regConfirmationCount.textContent = `${len} / 64`;
    if (len > 0 && len < 8) regConfirmationCount.style.color = "red";
    else if (len > 60) regConfirmationCount.style.color = "orange";
    else regConfirmationCount.style.color = "gray";
  });

  // Validate form
  document.getElementById("registerForm").addEventListener("submit", (e) => {
    if (regUsername.value.trim().length === 0) {
      e.preventDefault();
      alert("Username cannot be empty or spaces only.");
    } else if (
      regUsername.value.trim().length < 6 ||
      regUsername.value.trim().length > 30
    ) {
      e.preventDefault();
      alert("Username must be between 6 and 30 characters long.");
    }

    if (regPassword.value.length < 8 || regPassword.value.length > 64) {
      e.preventDefault();
      alert("Password must be between 8 and 64 characters long.");
    } else if (regPassword.value !== regConfirmation.value) {
      e.preventDefault();
      alert("Password must match Confirmation.");
    }
  });
}

// =====================
// Login Page
// =====================
const logUsername = document.getElementById("logUsername");
const logPassword = document.getElementById("logPassword");

if (logUsername && logPassword) {
  // const logUsernameCount = document.getElementById("logUsernameCount");
  // const logPasswordCount = document.getElementById("logPasswordCount");

  // // Username live counter
  // logUsername.addEventListener("input", () => {
  //   const len = logUsername.value.length;
  //   logUsernameCount.textContent = `${len} / 30`;
  //   logUsernameCount.style.color = len > 25 ? "orange" : "gray";
  // });

  // // Password length counter
  // logPassword.addEventListener("input", () => {
  //   const len = logPassword.value.length;
  //   // logPasswordCount.textContent = `${len} / 64`;
  //   if (len < 8 && len > 0) logPasswordCount.style.color = "red";
  //   else if (len > 60) logPasswordCount.style.color = "orange";
  //   else logPasswordCount.style.color = "gray";
  // });

  // Validate password before submission
  document.getElementById("loginForm").addEventListener("submit", (e) => {
    if (logUsername.value.trim().length === 0) {
      e.preventDefault();
      alert("Username cannot be empty or spaces only.");
    } else if (
      logUsername.value.trim().length < 6 ||
      logUsername.value.trim().length > 30
    ) {
      e.preventDefault();
      alert("Username must be between 6 and 30 characters long.");
    }

    if (logPassword.value.length < 8 || logPassword.value.length > 64) {
      e.preventDefault();
      alert("Password must be between 8 and 64 characters long.");
    }
  });
}

// // color tasks according to priority
// function priorityColor(val) {
//   if (val === "low") {
//     return "🟢";
//   } else if (val === "medium") {
//     return "🟡";
//   } else if (val === "high") {
//     return "🔴";
//   } else {
//     return "";
//   }
// }

// // repeat icon
// function repeatIcon(val) {
//   if (val === "daily" || val === "weekly" || val === "monthly") {
//     return "🔁";
//   } else {
//     return "";
//   }
// }

// ----------------------------------------------------------------

// Delegated listener for task row click -> open modal

document.addEventListener("click", function (e) {
  const row = e.target.closest(".taskRow");
  if (row && !e.target.closest("button, input")) {
    // console.log("✅ Row clicked:", row.dataset.id);
    const id = row.dataset.id;
    const title = row.querySelector(".title")?.textContent.trim() || "";
    const notes = row.querySelector(".notes")?.textContent.trim() || "";
    const repeat = row.querySelector(".repeat")?.textContent.trim() || "";
    openRowModal({ id, title, notes, repeat });
  }
});

// Safe escaping
function escapeHTML(str) {
  if (!str) return "";
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

// Build & display modal
function openRowModal({ id, title, notes, repeat }) {
  const modalHTML = `
    <div class="rowModal active" data-id="${id}">
      <div class="rowModalContent">
        <button class="closeBtn" title="Close">&times;</button>
        <div class="title">${escapeHTML(title)}</div>
        <div class="notes">${escapeHTML(notes)}</div>
        <div class="repeat">${escapeHTML(repeat)}</div>
        <div class="actions">
          <button class="editBtn" data-id="${id}">✏️</button>
          <button class="deleteBtn" data-id="${id}">🗑️</button>
        </div>
      </div>
    </div>`;
  document.getElementById("rowModalContainer").innerHTML = modalHTML;
}

// Close rowModal (click outside or X)
document.addEventListener("click", (e) => {
  const rowModal = document.querySelector(".rowModal.active");
  if (!rowModal) return;
  if (
    e.target.classList.contains("rowModal") ||
    e.target.classList.contains("closeBtn")
  ) {
    // Fade out first
    rowModal.classList.remove("active");
    setTimeout(() => rowModal.remove(), 200); // match CSS 0.2s transition
  }
});

// highlight current navbar link
document.querySelectorAll(".nav a").forEach((link) => {
  if (link.pathname === window.location.pathname) {
    link.classList.add("active");
  }
});

// show more button for upcoming / tasks
document.addEventListener("click", function (e) {
  const btn = e.target.closest(".toggle-btn");
  if (!btn) return;

  const target = btn.dataset.target;
  const extras = document.querySelectorAll(`.extra-${target}`);
  extras.forEach((el) => el.classList.toggle("hidden"));

  const expanded = extras[0] && !extras[0].classList.contains("hidden");
  btn.textContent = expanded ? "Show less" : "Show more";
});

// toggle retiredHabits
document.addEventListener("click", async (e) => {
  const toggle = e.target.closest("#toggleRetired");
  if (toggle) {
    const retired = document.getElementById("retiredHabits");
    retired.classList.toggle("hidden");
    toggle.textContent = retired.classList.contains("hidden")
      ? "Show Retired Habits"
      : "Hide Retired Habits";
  }
});

// Bulk delete all retired habits
document.addEventListener("click", async (e) => {
  if (e.target.id !== "deleteAllRetired") return;

  if (!confirm("Are you sure you want to delete ALL retired habits?")) return;

  const resp = await fetch("/delete_retired", { method: "DELETE" });
  if (resp.ok) {
    alert("All retired habits deleted.");
    document.querySelector("#retiredHabits")?.remove();
    document.querySelector("#toggleRetired")?.remove();
    e.target.remove(); // remove the Delete All button itself
  } else {
    alert("Failed to delete retired habits.");
  }
});
