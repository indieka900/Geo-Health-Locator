(() => {
  const root0 = () => document.documentElement;
  const toggle = document.querySelector('[data-public-menu]');
  const nav = document.querySelector('[data-public-nav]');
  if (toggle && nav) {
    const mobileQuery = window.matchMedia('(max-width: 860px)');
    const setOpen = (open) => {
      nav.classList.toggle('open', open);
      toggle.setAttribute('aria-expanded', String(open));
      toggle.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation');
    };
    toggle.addEventListener('click', () => setOpen(!nav.classList.contains('open')));
    nav.addEventListener('click', (event) => {
      if (event.target.closest('a')) setOpen(false);
    });
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && nav.classList.contains('open')) {
        event.preventDefault();
        setOpen(false);
        toggle.focus();
      }
    });
    mobileQuery.addEventListener('change', () => setOpen(false));
  }

  const sidebar = document.querySelector('[data-clinical-sidebar]');
  const sidebarToggle = document.querySelector('[data-clinical-menu]');
  const overlay = document.querySelector('[data-sidebar-overlay]');
  if (sidebar && sidebarToggle && overlay) {
    const mobileQuery = window.matchMedia('(max-width: 860px)');
    const focusableSelector = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
    let previouslyFocused = null;

    const updateAccessibility = (open) => {
      const hidden = mobileQuery.matches && !open;
      sidebar.inert = hidden;
      if (hidden) sidebar.setAttribute('aria-hidden', 'true');
      else sidebar.removeAttribute('aria-hidden');
      overlay.setAttribute('aria-hidden', String(!open));
    };

    const setOpen = (open, restoreFocus = true) => {
      const wasOpen = sidebar.classList.contains('open');
      if (open && !wasOpen) previouslyFocused = document.activeElement;
      sidebar.classList.toggle('open', open);
      overlay.classList.toggle('open', open);
      sidebarToggle.setAttribute('aria-expanded', String(open));
      sidebarToggle.setAttribute('aria-label', open ? 'Close clinical navigation' : 'Open clinical navigation');
      document.body.style.overflow = open && mobileQuery.matches ? 'hidden' : '';
      updateAccessibility(open);
      if (open && mobileQuery.matches) {
        (sidebar.querySelector(focusableSelector) || sidebarToggle).focus();
      } else if (!open && restoreFocus && wasOpen && mobileQuery.matches) {
        (previouslyFocused || sidebarToggle).focus();
      }
    };

    sidebarToggle.addEventListener('click', () => setOpen(!sidebar.classList.contains('open')));
    overlay.addEventListener('click', () => setOpen(false));
    sidebar.addEventListener('click', (event) => {
      if (event.target.closest('a')) setOpen(false);
    });
    document.addEventListener('keydown', (event) => {
      if (!mobileQuery.matches || !sidebar.classList.contains('open')) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        setOpen(false);
        return;
      }
      if (event.key !== 'Tab') return;
      const focusable = [...sidebar.querySelectorAll(focusableSelector)].filter(
        (element) => element.getClientRects().length > 0,
      );
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    });
    mobileQuery.addEventListener('change', () => setOpen(false, false));
    updateAccessibility(false);
  }

  document.querySelectorAll('[data-registration-form]').forEach((form) => {
    const steps = [...form.querySelectorAll('[data-step-panel]')];
    const progressSteps = [...form.querySelectorAll('[data-progress-step]')];
    const currentStepLabel = form.querySelector('[data-current-step]');
    const totalStepsLabel = form.querySelector('[data-total-steps]');
    const submitActions = form.querySelector('[data-registration-submit]');
    if (!steps.length) return;
    let activeStep = 0;

    const showStep = (index, moveFocus = true) => {
      activeStep = Math.max(0, Math.min(index, steps.length - 1));
      steps.forEach((step, stepIndex) => {
        step.hidden = stepIndex !== activeStep;
      });
      progressSteps.forEach((step, stepIndex) => {
        step.classList.toggle('is-active', stepIndex === activeStep);
        step.classList.toggle('is-complete', stepIndex < activeStep);
        if (stepIndex === activeStep) step.setAttribute('aria-current', 'step');
        else step.removeAttribute('aria-current');
      });
      if (currentStepLabel) currentStepLabel.textContent = String(activeStep + 1);
      if (totalStepsLabel) totalStepsLabel.textContent = String(steps.length);
      form.querySelectorAll('[data-step-back]').forEach((button) => {
        button.hidden = activeStep === 0;
      });
      form.querySelectorAll('[data-step-next]').forEach((button) => {
        button.hidden = activeStep === steps.length - 1;
      });
      if (submitActions) submitActions.hidden = activeStep !== steps.length - 1;
      if (moveFocus) {
        const title = steps[activeStep].querySelector('.form-step-title');
        if (title) title.focus();
      }
    };

    form.querySelectorAll('[data-step-next]').forEach((button) => {
      button.addEventListener('click', () => {
        const step = button.closest('[data-step-panel]');
        if (step.reportValidity()) showStep(activeStep + 1);
      });
    });
    form.querySelectorAll('[data-step-back]').forEach((button) => {
      button.addEventListener('click', () => showStep(activeStep - 1));
    });
    form.addEventListener('invalid', (event) => {
      const step = event.target.closest('[data-step-panel]');
      if (!step) return;
      const stepIndex = steps.indexOf(step);
      if (stepIndex > -1 && step.hidden) showStep(stepIndex, false);
    }, true);
    form.addEventListener('submit', (event) => {
      if (activeStep === steps.length - 1) return;
      event.preventDefault();
      const step = steps[activeStep];
      if (step.reportValidity()) showStep(activeStep + 1);
    });

    showStep(0, false);
    const firstError = form.querySelector('.field-error');
    if (firstError) {
      const errorStep = firstError.closest('[data-step-panel]');
      const errorIndex = steps.indexOf(errorStep);
      if (errorIndex > -1) {
        showStep(errorIndex, false);
        requestAnimationFrame(() => firstError.scrollIntoView({ block: 'center' }));
      }
    }
  });

  document.querySelectorAll('[data-geolocate]').forEach((button) => {
    const status = document.querySelector(button.dataset.status || '');
    button.addEventListener('click', () => {
      if (!navigator.geolocation) {
        if (status) status.textContent = 'Location is not supported by this browser.';
        return;
      }
      button.disabled = true;
      if (status) status.textContent = 'Requesting your location…';
      navigator.geolocation.getCurrentPosition((position) => {
        const latitude = document.querySelector('[data-latitude]');
        const longitude = document.querySelector('[data-longitude]');
        if (latitude) latitude.value = position.coords.latitude.toFixed(6);
        if (longitude) longitude.value = position.coords.longitude.toFixed(6);
        if (status) status.textContent = 'Location added. You can review the coordinates before submitting.';
        button.disabled = false;
      }, () => {
        if (status) status.textContent = 'We could not access your location. Check your browser permission and try again.';
        button.disabled = false;
      }, { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 });
    });
  });

  document.querySelectorAll('[data-confirm]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });

  // Scroll reveal (choreograph skill): one entrance per group, cards rise with
  // shrinking gaps (0/70/120/150ms), only the first four stagger. Public pages only.
  if (root0().classList.contains('motion-ready') && !document.body.classList.contains('clinical-body')) {
    const groups = document.querySelectorAll('.grid-2, .grid-3, .photo-mosaic, .tracker-summary, .report-list, .info-list');
    const gaps = [0, 70, 120, 150];
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        entry.target.classList.add('is-in');
        observer.unobserve(entry.target);
      });
    }, { rootMargin: '0px 0px -8% 0px', threshold: 0.12 });
    groups.forEach((group) => {
      [...group.children].forEach((child, index) => {
        if (child.hidden) return;
        child.setAttribute('data-reveal', '');
        child.style.setProperty('--delay', `${gaps[Math.min(index, gaps.length - 1)]}ms`);
        child.style.setProperty('--rise', index === 0 ? '16px' : '10px');
        observer.observe(child);
      });
    });
  }

  // Demo accounts (DEBUG only): one click fills the sign-in form and submits it.
  document.querySelectorAll('[data-demo-fill]').forEach((button) => {
    button.addEventListener('click', () => {
      const form = document.querySelector('.auth-card form, main form');
      if (!form) return;
      const set = (name, value) => {
        const input = form.querySelector('[name="' + name + '"]');
        if (input) input.value = value || '';
      };
      set('email', button.dataset.email);
      set('password', button.dataset.password);
      set('kmdb_number', button.dataset.kmdb);
      document.querySelectorAll('[data-demo-fill]').forEach((b) => {
        b.disabled = true;
        b.setAttribute('aria-pressed', String(b === button));
      });
      button.classList.add('is-loading');
      const label = button.querySelector('[data-demo-label]');
      if (label) label.textContent = 'Signing in\u2026';
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    });
  });

  // Theme: explicit choice is remembered; otherwise follow the OS setting.
  const root = document.documentElement;
  const store = {
    get: (key) => { try { return localStorage.getItem(key); } catch (e) { return null; } },
    set: (key, value) => { try { localStorage.setItem(key, value); } catch (e) { /* private mode */ } },
  };
  const themeMeta = document.querySelector('meta[name="theme-color"]');
  const applyTheme = (theme) => {
    root.dataset.theme = theme;
    document.querySelectorAll('[data-theme-toggle]').forEach((button) => {
      button.setAttribute('aria-label', theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme');
      button.setAttribute('aria-pressed', String(theme === 'dark'));
    });
    if (themeMeta) themeMeta.setAttribute('content', theme === 'dark' ? '#031a1d' : '#062c30');
    document.dispatchEvent(new CustomEvent('gh:themechange', { detail: theme }));
  };
  applyTheme(root.dataset.theme === 'dark' ? 'dark' : 'light');
  document.querySelectorAll('[data-theme-toggle]').forEach((button) => {
    button.addEventListener('click', () => {
      const next = root.dataset.theme === 'dark' ? 'light' : 'dark';
      store.set('gh-theme', next);
      applyTheme(next);
    });
  });
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', (event) => {
    if (!store.get('gh-theme')) applyTheme(event.matches ? 'dark' : 'light');
  });

  // SOS bar collapses into a floating call button.
  const sosClose = document.querySelector('[data-sos-close]');
  if (sosClose) {
    sosClose.addEventListener('click', () => {
      root.classList.add('sos-dismissed');
      store.set('gh-sos', 'hidden');
      const fab = document.querySelector('[data-sos-fab]');
      if (fab) fab.focus();
    });
  }

  // Installable app + offline fallback.
  let deferredInstall = null;
  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault();
    deferredInstall = event;
    document.querySelectorAll('[data-install]').forEach((button) => { button.hidden = false; });
  });
  document.querySelectorAll('[data-install]').forEach((button) => {
    button.addEventListener('click', async () => {
      if (!deferredInstall) return;
      deferredInstall.prompt();
      await deferredInstall.userChoice;
      deferredInstall = null;
      button.hidden = true;
    });
  });
  if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost' || location.hostname === '127.0.0.1')) {
    window.addEventListener('load', () => {
      navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => { /* offline support is optional */ });
    });
  }
})();
