(() => {
  'use strict';

  const SCHOOL_PHONE_E164 = '918228008442';
  const MAPS_EMBED_SRC =
    'https://www.google.com/maps?q=Nakardei,Sugauli,East%20Champaran,Bihar%20845431&output=embed';
  const MAPS_LINK_URL =
    'https://www.google.com/maps/search/?api=1&query=Nakardei+Sugauli+East+Champaran+Bihar+845431';
  const MAX_WA_URL_LEN = 1900;
  const SUBMIT_DEBOUNCE_MS = 600;

  /* 1. Dynamic copyright year */
  const yearEl = document.getElementById('year');
  if (yearEl) {
    yearEl.textContent = String(new Date().getFullYear());
  }

  /* 2. Save-Data / slow-network signal (guarded against SecurityError in hardened WebViews) */
  let conn = null;
  try {
    conn = navigator.connection || navigator.mozConnection || navigator.webkitConnection || null;
  } catch (_) {
    conn = null;
  }
  const isConstrained = Boolean(
    conn && (conn.saveData || conn.effectiveType === '2g' || conn.effectiveType === 'slow-2g')
  );
  if (isConstrained) {
    document.documentElement.dataset.network = 'constrained';
  }

  /* Shared inert helper for modal overlays */
  function setElementsInert(selectors, inert) {
    selectors.forEach((selector) => {
      const el = document.querySelector(selector);
      if (el) {
        el.inert = Boolean(inert);
      }
    });
  }

  /* 3. Accessible mobile navigation drawer */
  const menuBtn = document.getElementById('menu');
  const nav = document.getElementById('links');
  const scrim = document.getElementById('nav-scrim');
  const desktopMq = window.matchMedia('(min-width: 1024px)');
  const navBackgroundSelectors = ['#main-content', '.site-footer', '.mobile-action-bar'];

  function getNavFocusable() {
    if (!menuBtn || !nav) return [];
    return [menuBtn, ...Array.from(nav.querySelectorAll('a[href]'))];
  }

  function setMenuOpen(open, restoreFocus) {
    if (!menuBtn || !nav) return;
    nav.classList.toggle('open', open);
    menuBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
    menuBtn.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
    document.body.classList.toggle('nav-open', open);
    if (scrim) {
      scrim.hidden = !open;
    }
    setElementsInert(navBackgroundSelectors, open);
    if (!open && restoreFocus) {
      menuBtn.focus();
    }
  }

  if (menuBtn && nav) {
    menuBtn.addEventListener('click', () => {
      const isOpen = nav.classList.contains('open');
      setMenuOpen(!isOpen, false);
    });

    nav.querySelectorAll('a').forEach((link) => {
      link.addEventListener('click', () => {
        if (nav.classList.contains('open')) {
          setMenuOpen(false, false);
        }
      });
    });

    if (scrim) {
      scrim.addEventListener('click', () => setMenuOpen(false, true));
    }

    document.addEventListener('click', (event) => {
      if (!nav.classList.contains('open')) return;
      if (!nav.contains(event.target) && !menuBtn.contains(event.target)) {
        setMenuOpen(false, false);
      }
    });

    document.addEventListener('keydown', (event) => {
      if (!nav.classList.contains('open')) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        setMenuOpen(false, true);
        return;
      }
      if (event.key === 'Tab') {
        const focusable = getNavFocusable();
        if (!focusable.length) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        const active = document.activeElement;
        if (!focusable.includes(active)) {
          event.preventDefault();
          (event.shiftKey ? last : first).focus();
        } else if (event.shiftKey && active === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && active === last) {
          event.preventDefault();
          first.focus();
        }
      }
    });

    const handleMqChange = () => {
      if (desktopMq.matches && nav.classList.contains('open')) {
        setMenuOpen(false, false);
      }
    };
    if (desktopMq.addEventListener) {
      desktopMq.addEventListener('change', handleMqChange);
    }
  }

  /* 4. Accessible Gallery Lightbox Modal (dynamic <picture> with AVIF -> WebP -> JPG) */
  const triggers = Array.from(document.querySelectorAll('[data-lightbox-index]'));
  const lightbox = document.getElementById('lightbox');
  const lbDialog = lightbox ? lightbox.querySelector('.lightbox-dialog') : null;
  const lbStage = lightbox ? lightbox.querySelector('.lightbox-stage') : null;
  const lbCaption = document.getElementById('lightbox-caption');
  const lbCounter = document.getElementById('lightbox-counter');
  const lbClose = document.getElementById('lightbox-close');
  const lbPrev = document.getElementById('lightbox-prev');
  const lbNext = document.getElementById('lightbox-next');
  const modalBackgroundSelectors = [
    '.utility-bar',
    '.site-header',
    '#main-content',
    '.site-footer',
    '.mobile-action-bar'
  ];

  let activeIndex = -1;
  let lastTrigger = null;

  function renderLightboxSlide(index) {
    if (!triggers.length || !lbStage) return;
    const total = triggers.length;
    activeIndex = (index + total) % total;
    const btn = triggers[activeIndex];
    const thumbImg = btn.querySelector('img');

    const avifSrc = isConstrained
      ? (btn.dataset.liteAvif || btn.dataset.fullAvif || '')
      : (btn.dataset.fullAvif || '');
    const webpSrc = isConstrained
      ? (btn.dataset.liteSrc || btn.dataset.fullSrc || '')
      : (btn.dataset.fullSrc || '');
    const jpgSrc = btn.dataset.fullJpg || (thumbImg ? thumbImg.src : webpSrc);

    const picture = document.createElement('picture');
    if (avifSrc) {
      const sAvif = document.createElement('source');
      sAvif.type = 'image/avif';
      sAvif.srcset = avifSrc;
      picture.append(sAvif);
    }
    if (webpSrc) {
      const sWebp = document.createElement('source');
      sWebp.type = 'image/webp';
      sWebp.srcset = webpSrc;
      picture.append(sWebp);
    }

    const img = document.createElement('img');
    img.id = 'lightbox-img';
    img.alt = btn.dataset.alt || (thumbImg ? thumbImg.alt : '');
    if (thumbImg && thumbImg.getAttribute('width') && thumbImg.getAttribute('height')) {
      img.width = Number(thumbImg.getAttribute('width'));
      img.height = Number(thumbImg.getAttribute('height'));
    }
    img.decoding = 'async';
    img.src = jpgSrc;

    img.addEventListener('error', () => {
      if (!lbStage) return;
      const note = document.createElement('p');
      note.className = 'lightbox-offline-note';
      note.setAttribute('role', 'status');
      note.textContent =
        'This photograph is not saved offline. Reconnect to view it full size, or close to continue.';
      lbStage.replaceChildren(note);
    }, { once: true });

    picture.append(img);
    lbStage.replaceChildren(picture);

    if (lbCaption) {
      lbCaption.textContent = btn.dataset.caption || '';
    }
    if (lbCounter) {
      lbCounter.textContent = `${activeIndex + 1} / ${total}`;
    }
  }

  function openLightbox(index, triggerEl) {
    if (!lightbox) return;
    lastTrigger = triggerEl || document.activeElement;
    renderLightboxSlide(index);
    lightbox.hidden = false;
    document.body.classList.add('modal-open');
    setElementsInert(modalBackgroundSelectors, true);
    if (lbClose) {
      lbClose.focus();
    }
  }

  function closeLightbox() {
    if (!lightbox || lightbox.hidden) return;
    lightbox.hidden = true;
    document.body.classList.remove('modal-open');
    setElementsInert(modalBackgroundSelectors, false);
    if (lbStage) {
      lbStage.replaceChildren();
    }
    if (lastTrigger && typeof lastTrigger.focus === 'function') {
      lastTrigger.focus();
    }
    lastTrigger = null;
  }

  if (lightbox && triggers.length) {
    triggers.forEach((btn, idx) => {
      btn.addEventListener('click', () => openLightbox(idx, btn));
    });

    if (lbClose) lbClose.addEventListener('click', closeLightbox);
    if (lbPrev) lbPrev.addEventListener('click', () => renderLightboxSlide(activeIndex - 1));
    if (lbNext) lbNext.addEventListener('click', () => renderLightboxSlide(activeIndex + 1));

    lightbox.addEventListener('click', (event) => {
      const target = event.target;
      if (
        target === lightbox ||
        target === lbDialog ||
        target === lbStage ||
        (lbStage && target.tagName === 'PICTURE' && lbStage.contains(target))
      ) {
        closeLightbox();
      }
    });

    document.addEventListener('keydown', (event) => {
      if (lightbox.hidden) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        closeLightbox();
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault();
        renderLightboxSlide(activeIndex - 1);
      } else if (event.key === 'ArrowRight') {
        event.preventDefault();
        renderLightboxSlide(activeIndex + 1);
      } else if (event.key === 'Tab') {
        const focusable = [lbClose, lbPrev, lbNext].filter(Boolean);
        if (!focusable.length) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        const active = document.activeElement;
        if (!focusable.includes(active)) {
          event.preventDefault();
          (event.shiftKey ? last : first).focus();
        } else if (event.shiftKey && active === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && active === last) {
          event.preventDefault();
          first.focus();
        }
      }
    });
  }

  /* 5. Click-to-load Google Maps facade (zero iframe until requested) */
  const loadMapBtn = document.getElementById('load-map');
  const mapContainer = document.getElementById('map-container');

  if (loadMapBtn && mapContainer) {
    loadMapBtn.addEventListener('click', () => {
      if (mapContainer.querySelector('iframe')) return;

      const iframe = document.createElement('iframe');
      iframe.className = 'map-frame';
      iframe.title = 'Shehra Public School location on Google Maps';
      iframe.loading = 'lazy';
      iframe.referrerPolicy = 'no-referrer-when-downgrade';
      iframe.allowFullscreen = true;
      iframe.src = MAPS_EMBED_SRC;

      const caption = document.createElement('div');
      caption.className = 'map-caption';
      const label = document.createElement('span');
      const pinSpan = document.createElement('span');
      pinSpan.className = 'nowrap';
      pinSpan.textContent = 'Bihar – 845431';
      label.append('Nakardei, Sugauli, East Champaran, ', pinSpan);

      const ext = document.createElement('a');
      ext.href = MAPS_LINK_URL;
      ext.target = '_blank';
      ext.rel = 'noopener noreferrer';
      ext.textContent = 'Open in Google Maps';
      caption.append(label, ext);

      mapContainer.replaceChildren(iframe, caption);
      // Move keyboard focus onto the replacement link so it never drops to <body>.
      ext.focus();
    });
  }

  /* 6. Admission enquiry form: validation + WhatsApp handoff + inline fallback */
  const form = document.getElementById('enquiry');
  const phoneInput = document.getElementById('f-phone');
  const parentInput = document.getElementById('f-parent');
  const phoneError = document.getElementById('phone-error');
  const parentError = document.getElementById('parent-error');
  const statusBox = document.getElementById('form-status');
  let lastSubmitAt = 0;

  function toAsciiDigits(raw) {
    return String(raw || '').replace(/[\u0966-\u096F]/g, (ch) =>
      String(ch.charCodeAt(0) - 0x0966)
    );
  }

  function normalizePhoneDigits(raw) {
    const ascii = toAsciiDigits(raw).trim();
    if (!/^[\d+\s().-]+$/.test(ascii)) {
      return '';
    }
    const digits = ascii.replace(/\D+/g, '');
    if (digits.length === 14 && digits.startsWith('0091')) {
      return digits.slice(4);
    }
    if (digits.length === 13 && digits.startsWith('910')) {
      return digits.slice(3);
    }
    if (digits.length === 12 && digits.startsWith('91')) {
      return digits.slice(2);
    }
    if (digits.length === 11 && digits.startsWith('0')) {
      return digits.slice(1);
    }
    return digits;
  }

  function clearError(input, errorEl) {
    if (input) input.removeAttribute('aria-invalid');
    if (errorEl) {
      errorEl.textContent = '';
    }
  }

  function showError(input, errorEl, message) {
    if (input) input.setAttribute('aria-invalid', 'true');
    if (errorEl) {
      errorEl.textContent = message;
    }
  }

  function buildWhatsAppUrl(fields) {
    const buildText = (msg) => [
      'Admission enquiry — Shehra Public School',
      `Parent / Guardian: ${fields.parentName}`,
      `Mobile: ${fields.digits}`,
      `Child's name: ${fields.student}`,
      `Class interested in: ${fields.selectedClass}`,
      `Option: ${fields.boarding}`,
      `Message: ${msg}`
    ].join('\n');

    let message = fields.message;
    let url = `https://wa.me/${SCHOOL_PHONE_E164}?text=${encodeURIComponent(buildText(message))}`;
    while (url.length > MAX_WA_URL_LEN && message.length > 0) {
      const nextLen = Math.max(0, Math.floor(message.length * 0.7) - 4);
      message = nextLen > 0 ? `${message.slice(0, nextLen)}…` : 'See phone call';
      url = `https://wa.me/${SCHOOL_PHONE_E164}?text=${encodeURIComponent(buildText(message))}`;
      if (message === 'See phone call') break;
    }
    return url;
  }

  if (phoneInput) {
    phoneInput.addEventListener('input', () => clearError(phoneInput, phoneError));
  }
  if (parentInput) {
    parentInput.addEventListener('input', () => clearError(parentInput, parentError));
  }

  if (form) {
    // Enable custom accessible validation only when JS is active (no-JS uses native browser checks).
    form.noValidate = true;

    form.addEventListener('submit', (event) => {
      event.preventDefault();
      clearError(parentInput, parentError);
      clearError(phoneInput, phoneError);
      if (statusBox) {
        statusBox.textContent = '';
      }

      const data = new FormData(form);
      const parentName = String(data.get('parent') || '').trim().slice(0, 100);
      const rawPhone = String(data.get('phone') || '').trim();
      const digits = normalizePhoneDigits(rawPhone);

      let firstInvalid = null;

      if (!parentName) {
        showError(parentInput, parentError, 'Please enter the parent or guardian name.');
        firstInvalid = firstInvalid || parentInput;
      }

      if (!/^[6-9]\d{9}$/.test(digits)) {
        showError(
          phoneInput,
          phoneError,
          'Please enter a valid 10-digit mobile number (for example, 82280 08442).'
        );
        firstInvalid = firstInvalid || phoneInput;
      }

      if (firstInvalid) {
        firstInvalid.focus();
        return;
      }

      const now = Date.now();
      if (now - lastSubmitAt < SUBMIT_DEBOUNCE_MS) {
        return;
      }
      lastSubmitAt = now;

      const student = String(data.get('student') || '').trim().slice(0, 100) || 'Not provided';
      const selectedClass = String(data.get('class') || '').trim() || 'Not selected';
      const boarding = String(data.get('boarding') || '').trim() || 'Not sure yet';
      const message = String(data.get('message') || '').trim().slice(0, 600) || 'None';

      const waUrl = buildWhatsAppUrl({ parentName, digits, student, selectedClass, boarding, message });

      // Render visible inline confirmation and fallback link before attempting popup open.
      if (statusBox) {
        const msgEl = document.createElement('p');
        msgEl.textContent =
          'Your enquiry message is ready. If WhatsApp did not open automatically, use the link below or call 082280 08442.';
        const fallback = document.createElement('a');
        fallback.href = waUrl;
        fallback.target = '_blank';
        fallback.rel = 'noopener noreferrer';
        fallback.textContent = 'Open enquiry in WhatsApp';
        statusBox.append(msgEl, fallback);
        if (typeof statusBox.scrollIntoView === 'function') {
          statusBox.scrollIntoView({ block: 'nearest' });
        }
      }

      try {
        window.open(waUrl, '_blank', 'noopener,noreferrer');
      } catch (_) {
        /* Inline fallback link above covers strict popup blockers */
      }
    });
  }

  /* 7. Offline Service Worker registration */
  if (
    'serviceWorker' in navigator &&
    (location.protocol === 'https:' || location.hostname === '127.0.0.1' || location.hostname === 'localhost')
  ) {
    window.addEventListener('load', () => {
      navigator.serviceWorker.register('./sw.js').catch(() => {
        /* Silently ignore registration errors on unsupported previews */
      });
    });
  }
})();
