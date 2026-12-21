const evidenceFilter = document.getElementById("evidence-filter");
const evidenceQuery = document.getElementById("evidence-query");
const evidenceCount = document.getElementById("evidence-count");

function searchable(text) {
    return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

const evidenceRows = Array.from(document.querySelectorAll("#evidence-rows tr"), (row) => ({
    row,
    text: searchable(Array.from(row.cells, (cell) => cell.textContent).join(" ")),
}));

function updateEvidence() {
    const terms = searchable(evidenceQuery.value).trim().split(/\s+/).filter(Boolean);
    let visible = 0;
    for (const { row, text } of evidenceRows) {
        row.hidden = !terms.every((term) => text.includes(term));
        if (!row.hidden) visible++;
    }
    evidenceCount.textContent = "Výsledky " + visible + " z " + evidenceRows.length;
}

evidenceFilter.hidden = false;
evidenceQuery.addEventListener("input", updateEvidence);
updateEvidence();
