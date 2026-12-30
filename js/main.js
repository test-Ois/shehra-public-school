(() => {
  'use strict';

  const SCHOOL_PHONE_E164 = '918228008442';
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
  const desktopMq = window.matchMedia('(min-width: 900px)');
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
        'This photograph is not saved offline. Reconnect to view it full size, or close to continue';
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

  /* 5. Admission enquiry form: validation + WhatsApp handoff + inline fallback */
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
        showError(parentInput, parentError, 'Please enter the parent or guardian name');
        firstInvalid = firstInvalid || parentInput;
      }

      if (!/^[6-9]\d{9}$/.test(digits)) {
        showError(
          phoneInput,
          phoneError,
          'Please enter a valid 10-digit mobile number (for example, 82280 08442)'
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
          'Your enquiry message is ready. If WhatsApp did not open automatically, use the link below or call 082280 08442';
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

  /* 6. Interactive Scroll Progress Rail & Active Nav Highlight */
  const progressBar = document.getElementById('scroll-progress');
  const reducedMotionMq = window.matchMedia('(prefers-reduced-motion: reduce)');
  if (progressBar) {
    let currentRatio = 0;
    let targetRatio = 0;
    let rafId = null;

    const getRatio = () => {
      const docEl = document.documentElement;
      const maxScroll = Math.max(0, docEl.scrollHeight - window.innerHeight);
      return maxScroll > 0 ? Math.min(1, Math.max(0, window.scrollY / maxScroll)) : 0;
    };

    const tickProgress = () => {
      rafId = null;
      if (reducedMotionMq.matches) {
        currentRatio = targetRatio;
        progressBar.style.transform = `scaleX(${currentRatio.toFixed(4)})`;
        return;
      }
      const diff = targetRatio - currentRatio;
      if (Math.abs(diff) < 0.0008) {
        currentRatio = targetRatio;
        progressBar.style.transform = `scaleX(${currentRatio.toFixed(4)})`;
        return;
      }
      currentRatio += diff * 0.22;
      progressBar.style.transform = `scaleX(${currentRatio.toFixed(4)})`;
      rafId = window.requestAnimationFrame(tickProgress);
    };

    const scheduleProgress = () => {
      targetRatio = getRatio();
      if (!rafId) {
        rafId = window.requestAnimationFrame(tickProgress);
      }
    };
    window.addEventListener('scroll', scheduleProgress, { passive: true });
    window.addEventListener('resize', scheduleProgress, { passive: true });
    currentRatio = targetRatio = getRatio();
    progressBar.style.transform = `scaleX(${currentRatio.toFixed(4)})`;
  }

  const navLinks = Array.from(document.querySelectorAll('.nav-list a[href^="#"]'));
  if (navLinks.length && 'IntersectionObserver' in window) {
    const sections = navLinks
      .map((a) => document.querySelector(a.getAttribute('href')))
      .filter(Boolean);
    const linkById = new Map(navLinks.map((a) => [a.getAttribute('href').slice(1), a]));

    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((e) => e.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio);
        if (!visible.length) return;
        const activeId = visible[0].target.id;
        navLinks.forEach((a) => a.removeAttribute('aria-current'));
        const activeLink = linkById.get(activeId);
        if (activeLink) activeLink.setAttribute('aria-current', 'location');
      },
      { rootMargin: '-25% 0px -60% 0px', threshold: [0.1, 0.3, 0.6] }
    );
    sections.forEach((sec) => observer.observe(sec));
  }

  /* 7. Interactive Hero Fact Explorer + Smart Form Prefill */
  const FACT_DETAILS = {
    classes: {
      text: 'Pre-primary, Primary (Classes I to V), and Upper Primary (Classes VI to VIII) under one roof',
      label: 'Enquire for Nursery',
      href: '#admissions',
      prefillClass: 'Nursery / Pre-Primary',
      prefillBoarding: '',
      openFaq: -1
    },
    medium: {
      text: 'English-medium instruction supported by Hindi, Mathematics, Science, and Social Studies',
      label: 'See learning stages',
      href: '#academics',
      prefillClass: '',
      prefillBoarding: '',
      openFaq: -1
    },
    curriculum: {
      text: 'Instruction follows the CBSE curriculum pattern — ask the office for book lists and affiliation status',
      label: 'Read CBSE FAQ',
      href: '#faq',
      prefillClass: '',
      prefillBoarding: '',
      openFaq: 1
    },
    boarding: {
      text: 'Hostel option available for families seeking residential care — call for age, supervision, and fee details',
      label: 'Enquire for Hostel',
      href: '#admissions',
      prefillClass: '',
      prefillBoarding: 'Hostel enquiry',
      openFaq: -1
    }
  };

  const factTabs = Array.from(document.querySelectorAll('.fact-tab[data-fact-key]'));
  const factPanel = document.getElementById('fact-panel');
  const factText = document.getElementById('fact-detail-text');
  const factAction = document.getElementById('fact-detail-action');
  const classSelect = document.getElementById('f-class');
  const boardingSelect = document.getElementById('f-boarding');

  function activateFactTab(key, moveFocus) {
    const data = FACT_DETAILS[key];
    if (!data) return;
    factTabs.forEach((tab) => {
      const selected = tab.dataset.factKey === key;
      tab.setAttribute('aria-selected', selected ? 'true' : 'false');
      tab.tabIndex = selected ? 0 : -1;
      if (selected && factPanel) {
        factPanel.setAttribute('aria-labelledby', tab.id);
      }
      if (selected && moveFocus) {
        tab.focus();
      }
    });
    const applyContent = () => {
      if (factText) factText.textContent = data.text;
      if (factAction) {
        factAction.setAttribute('href', data.href);
        const labelSpan = factAction.querySelector('span');
        if (labelSpan) labelSpan.textContent = data.label;
        factAction.dataset.prefillClass = data.prefillClass;
        factAction.dataset.prefillBoarding = data.prefillBoarding;
        factAction.dataset.openFaq = String(data.openFaq);
      }
      if (factPanel) factPanel.classList.remove('is-updating');
    };
    if (factPanel && !reducedMotionMq.matches) {
      factPanel.classList.add('is-updating');
      window.setTimeout(applyContent, 110);
    } else {
      applyContent();
    }
  }

  if (factTabs.length) {
    factTabs.forEach((tab, idx) => {
      tab.addEventListener('click', () => activateFactTab(tab.dataset.factKey, false));
      tab.addEventListener('keydown', (event) => {
        if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
          event.preventDefault();
          const nextIdx = (idx + (event.key === 'ArrowRight' ? 1 : -1) + factTabs.length) % factTabs.length;
          activateFactTab(factTabs[nextIdx].dataset.factKey, true);
        }
      });
    });
  }

  if (factAction) {
    factAction.addEventListener('click', () => {
      const pClass = factAction.dataset.prefillClass || '';
      const pBoard = factAction.dataset.prefillBoarding || '';
      const faqIdx = Number(factAction.dataset.openFaq || '-1');
      if (pClass && classSelect) {
        classSelect.value = pClass;
      }
      if (pBoard && boardingSelect) {
        boardingSelect.value = pBoard;
      }
      if (faqIdx >= 0) {
        const faqItems = document.querySelectorAll('#faq details.faq-item');
        if (faqItems[faqIdx]) {
          faqItems[faqIdx].open = true;
        }
      }
    });
  }

  document.querySelectorAll('[data-focus-enquiry]').forEach((cta) => {
    cta.addEventListener('click', () => {
      if (parentInput) {
        window.setTimeout(() => {
          parentInput.focus({ preventScroll: true });
        }, 420);
      }
    });
  });

  /* 8. Full-Bleed Auto-Playing Hero Background Slideshow (Lazy-hydrates slides 2-5 after LCP) */
  const HERO_BG_SLIDES = [
    {
      avifLg: 'public/images/campus/morning-assembly-480.avif 480w, public/images/campus/morning-assembly-800.avif 800w, public/images/campus/morning-assembly-1079.avif 1079w',
      avifSm: 'public/images/campus/morning-assembly-480.avif 480w, public/images/campus/morning-assembly-800.avif 800w',
      webpLg: 'public/images/campus/morning-assembly-480.webp 480w, public/images/campus/morning-assembly-800.webp 800w, public/images/campus/morning-assembly-1079.webp 1079w',
      webpSm: 'public/images/campus/morning-assembly-480.webp 480w, public/images/campus/morning-assembly-800.webp 800w',
      jpg: 'public/images/campus/morning-assembly-800.jpg',
      jpgSet: 'public/images/campus/morning-assembly-480.jpg 480w, public/images/campus/morning-assembly-800.jpg 800w',
      w: 1079,
      h: 783,
      pos: 'center 42%',
      caption: 'Morning assembly in the school courtyard, Nakardei'
    },
    {
      avifLg: 'public/images/campus/morning-pt-courtyard-480.avif 480w, public/images/campus/morning-pt-courtyard-800.avif 800w, public/images/campus/morning-pt-courtyard-1080.avif 1080w',
      avifSm: 'public/images/campus/morning-pt-courtyard-480.avif 480w, public/images/campus/morning-pt-courtyard-800.avif 800w',
      webpLg: 'public/images/campus/morning-pt-courtyard-480.webp 480w, public/images/campus/morning-pt-courtyard-800.webp 800w, public/images/campus/morning-pt-courtyard-1080.webp 1080w',
      webpSm: 'public/images/campus/morning-pt-courtyard-480.webp 480w, public/images/campus/morning-pt-courtyard-800.webp 800w',
      jpg: 'public/images/campus/morning-pt-courtyard-800.jpg',
      jpgSet: 'public/images/campus/morning-pt-courtyard-480.jpg 480w, public/images/campus/morning-pt-courtyard-800.jpg 800w',
      w: 1080,
      h: 788,
      pos: 'center 28%',
      caption: 'Daily physical exercise in front of the school building'
    },
    {
      avifLg: 'public/images/classrooms/handprint-tree-activity-480.avif 480w, public/images/classrooms/handprint-tree-activity-800.avif 800w',
      avifSm: 'public/images/classrooms/handprint-tree-activity-480.avif 480w, public/images/classrooms/handprint-tree-activity-800.avif 800w',
      webpLg: 'public/images/classrooms/handprint-tree-activity-480.webp 480w, public/images/classrooms/handprint-tree-activity-800.webp 800w',
      webpSm: 'public/images/classrooms/handprint-tree-activity-480.webp 480w, public/images/classrooms/handprint-tree-activity-800.webp 800w',
      jpg: 'public/images/classrooms/handprint-tree-activity-800.jpg',
      jpgSet: 'public/images/classrooms/handprint-tree-activity-480.jpg 480w, public/images/classrooms/handprint-tree-activity-800.jpg 800w',
      w: 800,
      h: 589,
      pos: 'center 24%',
      caption: 'Young learners during a creative handprint tree activity'
    },
    {
      avifLg: 'public/images/events/world-environment-day-480.avif 480w, public/images/events/world-environment-day-800.avif 800w',
      avifSm: 'public/images/events/world-environment-day-480.avif 480w, public/images/events/world-environment-day-800.avif 800w',
      webpLg: 'public/images/events/world-environment-day-480.webp 480w, public/images/events/world-environment-day-800.webp 800w',
      webpSm: 'public/images/events/world-environment-day-480.webp 480w, public/images/events/world-environment-day-800.webp 800w',
      jpg: 'public/images/events/world-environment-day-800.jpg',
      jpgSet: 'public/images/events/world-environment-day-480.jpg 480w, public/images/events/world-environment-day-800.jpg 800w',
      w: 800,
      h: 590,
      pos: 'center 32%',
      caption: 'Students celebrating World Environment Day in the courtyard'
    },
    {
      avifLg: 'public/images/events/poster-presentation-gate-480.avif 480w, public/images/events/poster-presentation-gate-800.avif 800w, public/images/events/poster-presentation-gate-1080.avif 1080w',
      avifSm: 'public/images/events/poster-presentation-gate-480.avif 480w, public/images/events/poster-presentation-gate-800.avif 800w',
      webpLg: 'public/images/events/poster-presentation-gate-480.webp 480w, public/images/events/poster-presentation-gate-800.webp 800w, public/images/events/poster-presentation-gate-1080.webp 1080w',
      webpSm: 'public/images/events/poster-presentation-gate-480.webp 480w, public/images/events/poster-presentation-gate-800.webp 800w',
      jpg: 'public/images/events/poster-presentation-gate-800.jpg',
      jpgSet: 'public/images/events/poster-presentation-gate-480.jpg 480w, public/images/events/poster-presentation-gate-800.jpg 800w',
      w: 1080,
      h: 472,
      pos: 'center 42%',
      caption: 'Students and teachers presenting handmade posters at the entrance gate'
    }
  ];

  const heroSection = document.getElementById('home');
  const heroLayerEls = Array.from(document.querySelectorAll('.hero-bg-slide[data-bg-slide]'));
  const heroDots = Array.from(document.querySelectorAll('.hero-dot[data-hero-slide]'));
  const heroCaption = document.getElementById('hero-caption');
  const heroPlay = document.getElementById('hero-play');

  if (heroSection && heroLayerEls.length && heroDots.length) {
    const SLIDE_MS = 5500;
    let heroIdx = 0;
    let userPaused = false;
    let isPlaying = false;
    let slideTimer = null;
    let progressRaf = null;
    let cycleStart = 0;
    let touchStartX = null;

    function hydrateHeroSlide(idx) {
      const layer = heroLayerEls[idx];
      const slide = HERO_BG_SLIDES[idx];
      if (!layer || !slide || layer.querySelector('picture')) return;

      const picture = document.createElement('picture');

      const sAvifLg = document.createElement('source');
      sAvifLg.media = '(min-width: 960px)';
      sAvifLg.type = 'image/avif';
      sAvifLg.srcset = slide.avifLg;
      sAvifLg.sizes = '100vw';
      picture.append(sAvifLg);

      const sAvifSm = document.createElement('source');
      sAvifSm.type = 'image/avif';
      sAvifSm.srcset = slide.avifSm;
      sAvifSm.sizes = '100vw';
      picture.append(sAvifSm);

      const sWebpLg = document.createElement('source');
      sWebpLg.media = '(min-width: 960px)';
      sWebpLg.type = 'image/webp';
      sWebpLg.srcset = slide.webpLg;
      sWebpLg.sizes = '100vw';
      picture.append(sWebpLg);

      const sWebpSm = document.createElement('source');
      sWebpSm.type = 'image/webp';
      sWebpSm.srcset = slide.webpSm;
      sWebpSm.sizes = '100vw';
      picture.append(sWebpSm);

      const img = document.createElement('img');
      img.src = slide.jpg;
      img.srcset = slide.jpgSet;
      img.sizes = '100vw';
      img.width = slide.w;
      img.height = slide.h;
      img.decoding = 'async';
      img.loading = 'eager';
      img.alt = '';
      img.style.objectPosition = slide.pos;
      picture.append(img);

      layer.append(picture);
    }

    function updateDotFills(activeIdx, ratio) {
      heroDots.forEach((dot, i) => {
        const fill = dot.querySelector('.hero-dot-fill');
        if (!fill) return;
        if (i < activeIdx) {
          fill.style.transform = 'scaleX(1)';
        } else if (i === activeIdx) {
          fill.style.transform = `scaleX(${Math.max(0, Math.min(1, ratio)).toFixed(4)})`;
        } else {
          fill.style.transform = 'scaleX(0)';
        }
      });
    }

    function cancelProgressTick() {
      if (progressRaf) {
        window.cancelAnimationFrame(progressRaf);
        progressRaf = null;
      }
    }

    function runProgressTick() {
      if (!isPlaying) return;
      const ratio = Math.min(1, (Date.now() - cycleStart) / SLIDE_MS);
      updateDotFills(heroIdx, ratio);
      if (ratio < 1) {
        progressRaf = window.requestAnimationFrame(runProgressTick);
      }
    }

    function restartHeroKenBurns(layer) {
      if (!layer || reducedMotionMq.matches) return;
      const img = layer.querySelector('img');
      if (!img) return;
      img.style.animation = 'none';
      void img.offsetWidth;
      img.style.animation = '';
    }

    function setHeroSlide(nextIndex, moveFocus) {
      const total = HERO_BG_SLIDES.length;
      const targetIdx = (nextIndex + total) % total;
      hydrateHeroSlide(targetIdx);
      hydrateHeroSlide((targetIdx + 1) % total);

      heroIdx = targetIdx;
      const slide = HERO_BG_SLIDES[heroIdx];

      heroLayerEls.forEach((layer, i) => {
        const active = i === heroIdx;
        layer.classList.toggle('is-active', active);
        if (active) restartHeroKenBurns(layer);
      });

      if (heroCaption) {
        heroCaption.textContent = slide.caption;
      }

      heroDots.forEach((dot, i) => {
        const selected = i === heroIdx;
        dot.setAttribute('aria-selected', selected ? 'true' : 'false');
        dot.tabIndex = selected ? 0 : -1;
        if (selected && moveFocus) dot.focus();
      });

      cycleStart = Date.now();
      cancelProgressTick();
      if (isPlaying && !reducedMotionMq.matches) {
        updateDotFills(heroIdx, 0);
        progressRaf = window.requestAnimationFrame(runProgressTick);
      } else {
        updateDotFills(heroIdx, 1);
      }
    }

    function syncPlayButton() {
      if (!heroPlay) return;
      heroPlay.setAttribute('aria-pressed', isPlaying ? 'true' : 'false');
      heroPlay.setAttribute(
        'aria-label',
        isPlaying ? 'Pause background slideshow' : 'Play background slideshow'
      );
      heroSection.classList.toggle('is-paused', !isPlaying);
    }

    function stopSlideshow() {
      isPlaying = false;
      if (slideTimer) {
        window.clearInterval(slideTimer);
        slideTimer = null;
      }
      cancelProgressTick();
      updateDotFills(heroIdx, 1);
      syncPlayButton();
    }

    function startSlideshow() {
      if (isPlaying || reducedMotionMq.matches) return;
      isPlaying = true;
      cycleStart = Date.now();
      syncPlayButton();
      hydrateHeroSlide((heroIdx + 1) % HERO_BG_SLIDES.length);
      progressRaf = window.requestAnimationFrame(runProgressTick);
      slideTimer = window.setInterval(() => {
        if (document.hidden) return;
        setHeroSlide(heroIdx + 1, false);
      }, SLIDE_MS);
    }

    heroDots.forEach((dot) => {
      dot.addEventListener('click', () => {
        const idx = Number(dot.dataset.heroSlide);
        setHeroSlide(idx, false);
        if (isPlaying) {
          window.clearInterval(slideTimer);
          slideTimer = window.setInterval(() => {
            if (document.hidden) return;
            setHeroSlide(heroIdx + 1, false);
          }, SLIDE_MS);
        }
      });
      dot.addEventListener('keydown', (event) => {
        if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
          event.preventDefault();
          const delta = event.key === 'ArrowRight' ? 1 : -1;
          setHeroSlide(heroIdx + delta, true);
        }
      });
    });

    if (heroPlay) {
      heroPlay.addEventListener('click', () => {
        if (isPlaying) {
          userPaused = true;
          stopSlideshow();
        } else {
          userPaused = false;
          startSlideshow();
        }
      });
    }

    heroSection.addEventListener('touchstart', (event) => {
      if (event.touches && event.touches.length === 1) {
        touchStartX = event.touches[0].clientX;
      }
    }, { passive: true });

    heroSection.addEventListener('touchend', (event) => {
      if (touchStartX === null || !event.changedTouches || !event.changedTouches.length) return;
      const dx = event.changedTouches[0].clientX - touchStartX;
      touchStartX = null;
      if (Math.abs(dx) >= 48) {
        setHeroSlide(heroIdx + (dx < 0 ? 1 : -1), false);
      }
    }, { passive: true });

    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        if (isPlaying) stopSlideshow();
      } else if (!userPaused && !reducedMotionMq.matches && !isConstrained) {
        startSlideshow();
      }
    });

    // Respect reduced motion & low-data Save-Data mode; auto-play smoothly otherwise
    if (reducedMotionMq.matches || isConstrained) {
      stopSlideshow();
    } else {
      syncPlayButton();
      const beginAutoPlay = () => {
        if (userPaused || document.hidden || isPlaying) return;
        hydrateHeroSlide(1);
        startSlideshow();
      };
      if (document.readyState === 'complete') {
        window.setTimeout(beginAutoPlay, 450);
      } else {
        window.addEventListener('load', () => window.setTimeout(beginAutoPlay, 450), { once: true });
      }
    }
  }

  /* 9. Smooth Blur-Fade Scroll Reveal (Below-the-fold only; instant Hero LCP) */
  if (!reducedMotionMq.matches && 'IntersectionObserver' in window) {
    const revealSelectors = [
      '#about .photo-figure',
      '#about .about-grid > div',
      '#academics .section-intro',
      '#academics .stage-row',
      '#academics .academics-note',
      '#campus-life .section-intro',
      '#campus-life .gallery-figure',
      '#campus-life .gallery-subheading',
      '#campus-life .gallery-closing',
      '#admissions .admissions-grid > div',
      '#faq .faq-intro',
      '#faq .faq-item',
      '#contact .section-intro',
      '#contact .contact-row',
      '#contact .map-container',
      '.site-footer .footer-grid > div'
    ];

    const targets = Array.from(document.querySelectorAll(revealSelectors.join(',')));
    if (targets.length) {
      const staggerCounters = new WeakMap();
      targets.forEach((el) => {
        el.setAttribute('data-reveal', '');
        const parent = el.parentElement;
        if (parent) {
          const idx = staggerCounters.get(parent) || 0;
          staggerCounters.set(parent, idx + 1);
          const delayMs = Math.min(idx * 55, 165);
          if (delayMs > 0) {
            el.style.setProperty('--reveal-delay', `${delayMs}ms`);
          }
        }
      });

      const showElement = (el) => {
        el.classList.add('is-visible');
      };

      const revealObserver = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              showElement(entry.target);
              revealObserver.unobserve(entry.target);
            }
          });
        },
        { rootMargin: '0px 0px -6% 0px', threshold: 0.04 }
      );

      const revealAboveAndInView = () => {
        const thresholdY = window.innerHeight * 1.04;
        targets.forEach((el) => {
          if (el.classList.contains('is-visible')) return;
          if (el.getBoundingClientRect().top <= thresholdY) {
            showElement(el);
            revealObserver.unobserve(el);
          }
        });
      };

      targets.forEach((el) => {
        if (el.getBoundingClientRect().top <= window.innerHeight * 1.02) {
          showElement(el);
        } else {
          revealObserver.observe(el);
        }
      });

      document.documentElement.classList.add('reveal-enabled');
      window.addEventListener('scroll', revealAboveAndInView, { passive: true });
      window.addEventListener('hashchange', () => window.setTimeout(revealAboveAndInView, 80));
    }
  }

  /* 10. Offline Service Worker registration */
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
