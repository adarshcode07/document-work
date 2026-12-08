const navbar = document.querySelector(".navbar");
const menuToggle = document.getElementById("menuToggle");
const navLinks = document.getElementById("navLinks");
const links = document.querySelectorAll(".nav-links a");

function setMenuOpen(isOpen) {
    if (!navLinks || !menuToggle) return;
    navLinks.classList.toggle("open", isOpen);
    menuToggle.textContent = isOpen ? "✕" : "☰";
    menuToggle.setAttribute("aria-expanded", String(isOpen));
}

function setActiveLink(targetHref) {
    links.forEach(item => {
        item.classList.toggle("active", item.getAttribute("href") === targetHref);
    });
}

if (menuToggle && navLinks) {
    // Open and close mobile navigation
    menuToggle.addEventListener("click", () => {
        const willOpen = !navLinks.classList.contains("open");
        setMenuOpen(willOpen);
    });

    // Update active link and close mobile menu after selecting a section
    links.forEach(link => {
        link.addEventListener("click", () => {
            setActiveLink(link.getAttribute("href"));
            setMenuOpen(false);
        });
    });

    // Close mobile menu when clicking outside the navbar
    document.addEventListener("click", event => {
        if (navbar && !navbar.contains(event.target) && navLinks.classList.contains("open")) {
            setMenuOpen(false);
        }
    });

    // Close mobile menu using Escape
    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && navLinks.classList.contains("open")) {
            setMenuOpen(false);
            menuToggle.focus();
        }
    });

    // Reset mobile menu state when resizing to desktop width
    const desktopQuery = window.matchMedia("(min-width: 701px)");
    const handleViewportChange = event => {
        if (event.matches) {
            setMenuOpen(false);
        }
    };
    if (desktopQuery.addEventListener) {
        desktopQuery.addEventListener("change", handleViewportChange);
    }
}

// Keep active navigation link synced with visible section while scrolling
if ("IntersectionObserver" in window) {
    const trackedSections = ["home", "morphweb", "about"]
        .map(id => document.getElementById(id))
        .filter(Boolean);

    const observer = new IntersectionObserver(
        entries => {
            entries.forEach(entry => {
                if (entry.isIntersecting) {
                    setActiveLink("#" + entry.target.id);
                }
            });
        },
        { rootMargin: "-35% 0px -55% 0px", threshold: 0 }
    );

    trackedSections.forEach(section => observer.observe(section));
}
