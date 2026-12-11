(() => {
  const quoteCard = document.getElementById("quote-card");
  const quoteEmpty = document.getElementById("quote-empty");
  const quoteDisplay = document.getElementById("quote-display");
  const featuredQuoteEl = document.getElementById("featured-quote");
  const featuredAuthorEl = document.getElementById("featured-author");
  const quoteStatusEl = document.getElementById("quote-status");
  const copyBtn = document.getElementById("copy-btn");

  const inlineError = document.getElementById("inline-error");
  const inlineErrorText = document.getElementById("inline-error-text");
  const retryBtn = document.getElementById("retry-btn");

  const newQuoteBtn = document.getElementById("new-quote-btn");
  const btnSpinner = document.getElementById("btn-spinner");
  const btnIcon = document.getElementById("btn-spark-icon");
  const newQuoteLabel = document.getElementById("new-quote-label");

  const historyCard = document.getElementById("history-card");
  const historyCountEl = document.getElementById("history-count");
  const historySkeleton = document.getElementById("history-skeleton");
  const historyEmpty = document.getElementById("history-empty");
  const historyList = document.getElementById("history-list");
  const toastRegion = document.getElementById("toast-region");

  let currentQuote = null;
  let isFetching = false;

  function formatRelativeTime(isoString) {
    const date = new Date(isoString);
    if (Number.isNaN(date.getTime())) {
      return "recently";
    }

    const diffSeconds = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
    if (diffSeconds < 10) return "just now";
    if (diffSeconds < 60) return `${diffSeconds}s ago`;

    const diffMinutes = Math.floor(diffSeconds / 60);
    if (diffMinutes < 60) {
      return diffMinutes === 1 ? "1 minute ago" : `${diffMinutes} minutes ago`;
    }

    const diffHours = Math.floor(diffMinutes / 60);
    if (diffHours < 24) {
      return diffHours === 1 ? "1 hour ago" : `${diffHours} hours ago`;
    }

    const diffDays = Math.floor(diffHours / 24);
    if (diffDays < 30) {
      return diffDays === 1 ? "1 day ago" : `${diffDays} days ago`;
    }

    return date.toLocaleDateString();
  }

  function formatFullLocalDate(isoString) {
    const date = new Date(isoString);
    if (Number.isNaN(date.getTime())) {
      return isoString;
    }
    return date.toLocaleString(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    });
  }

  function showToast(message, variant = "default") {
    const toast = document.createElement("div");
    toast.className = "toast";
    if (variant === "error") toast.classList.add("is-error");
    if (variant === "success") toast.classList.add("is-success");

    const text = document.createElement("span");
    text.textContent = message;
    toast.appendChild(text);

    toastRegion.appendChild(toast);
    window.setTimeout(() => {
      toast.remove();
    }, 3500);
  }

  function setInlineError(message) {
    if (!message) {
      inlineError.hidden = true;
      inlineErrorText.textContent = "";
      return;
    }
    inlineErrorText.textContent = message;
    inlineError.hidden = false;
  }

  function setFetchingState(fetching) {
    isFetching = fetching;
    newQuoteBtn.disabled = fetching;
    retryBtn.disabled = fetching;
    quoteCard.setAttribute("aria-busy", fetching ? "true" : "false");
    btnSpinner.hidden = !fetching;
    btnIcon.hidden = fetching;
    newQuoteLabel.textContent = fetching ? "Fetching..." : "New quote";
  }

  function renderFeaturedQuote(quote, saved) {
    currentQuote = quote;
    quoteEmpty.hidden = true;
    quoteDisplay.hidden = false;
    copyBtn.hidden = false;

    // Trigger a brief crossfade when updating the quote text.
    quoteDisplay.classList.add("is-transitioning");
    window.requestAnimationFrame(() => {
      featuredQuoteEl.textContent = quote.text;
      featuredAuthorEl.textContent = `— ${quote.author}`;
      quoteDisplay.classList.remove("is-transitioning");
    });

    quoteStatusEl.classList.toggle("is-saved", Boolean(saved));
    quoteStatusEl.textContent = saved
      ? "Saved to history"
      : "Already in your history";
  }

  function renderHistory(items, animateNewest = false) {
    historySkeleton.hidden = true;
    historyCard.setAttribute("aria-busy", "false");

    // Clear existing list items safely.
    while (historyList.firstChild) {
      historyList.removeChild(historyList.firstChild);
    }

    if (!Array.isArray(items) || items.length === 0) {
      historyEmpty.hidden = false;
      historyList.hidden = true;
      historyCountEl.textContent = "0 saved";
      return;
    }

    historyEmpty.hidden = true;
    historyList.hidden = false;
    historyCountEl.textContent =
      items.length >= 10
        ? "Showing the last 10"
        : `Showing ${items.length} of last 10`;

    items.slice(0, 10).forEach((item, index) => {
      const li = document.createElement("li");
      li.className = "history-item";
      if (animateNewest && index === 0) {
        li.classList.add("is-entering");
      }

      const quoteP = document.createElement("p");
      quoteP.className = "history-item-quote";
      quoteP.textContent = item.text;

      const metaDiv = document.createElement("div");
      metaDiv.className = "history-item-meta";

      const authorSpan = document.createElement("span");
      authorSpan.className = "history-item-author";
      authorSpan.textContent = item.author;

      const timeEl = document.createElement("time");
      timeEl.className = "history-item-time";
      timeEl.dateTime = item.fetched_at;
      timeEl.title = formatFullLocalDate(item.fetched_at);
      timeEl.textContent = formatRelativeTime(item.fetched_at);

      metaDiv.appendChild(authorSpan);
      metaDiv.appendChild(timeEl);

      li.appendChild(quoteP);
      li.appendChild(metaDiv);
      historyList.appendChild(li);
    });
  }

  async function loadInitialHistory() {
    historySkeleton.hidden = false;
    historyEmpty.hidden = true;
    historyList.hidden = true;
    historyCard.setAttribute("aria-busy", "true");

    try {
      const response = await fetch("/history");
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || "Could not load quote history.");
      }
      renderHistory(data.history || [], false);
    } catch (err) {
      historySkeleton.hidden = true;
      historyCard.setAttribute("aria-busy", "false");
      historyCountEl.textContent = "Unavailable";
      showToast(err.message || "Could not load quote history.", "error");
    }
  }

  async function requestNewQuote() {
    if (isFetching) return;

    setInlineError(null);
    setFetchingState(true);

    try {
      const response = await fetch("/quotes/new", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
      });

      let data = null;
      try {
        data = await response.json();
      } catch (_jsonErr) {
        data = null;
      }

      if (!response.ok) {
        const friendlyMessage =
          (data && data.error) ||
          "We couldn't reach the quote service. Please try again in a moment.";
        setInlineError(friendlyMessage);
        showToast(friendlyMessage, "error");
        return;
      }

      renderFeaturedQuote(data.quote, data.saved);
      renderHistory(data.history || [], Boolean(data.saved));
    } catch (_networkErr) {
      const friendlyMessage =
        "Network error while contacting the server. Please try again.";
      setInlineError(friendlyMessage);
      showToast(friendlyMessage, "error");
    } finally {
      setFetchingState(false);
    }
  }

  async function copyCurrentQuote() {
    if (!currentQuote) return;
    const formatted = `${currentQuote.text} - ${currentQuote.author}`;

    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        await navigator.clipboard.writeText(formatted);
      } else {
        const helper = document.createElement("textarea");
        helper.value = formatted;
        helper.setAttribute("readonly", "");
        helper.style.position = "fixed";
        helper.style.opacity = "0";
        document.body.appendChild(helper);
        helper.select();
        document.execCommand("copy");
        document.body.removeChild(helper);
      }
      showToast("Quote copied to clipboard.", "success");
    } catch (_err) {
      showToast("Could not copy quote to clipboard.", "error");
    }
  }

  newQuoteBtn.addEventListener("click", requestNewQuote);
  retryBtn.addEventListener("click", requestNewQuote);
  copyBtn.addEventListener("click", copyCurrentQuote);

  loadInitialHistory();
})();
