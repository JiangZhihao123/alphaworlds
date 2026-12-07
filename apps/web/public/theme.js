try {
  if (localStorage.getItem("alphaworlds-theme") === "dark") {
    document.documentElement.dataset.theme = "dark";
  }
} catch {}
