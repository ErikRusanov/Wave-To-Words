// Переменная для хранения исходного значения заголовка
let originalTitle = '';

// Переменная для отслеживания статуса транскрипта
let currentTranscriptStatus = '';

// Переменная для хранения EventSource соединения
let statusEventSource = null;

document.addEventListener('DOMContentLoaded', function() {
  // Скрываем навбар
  const navbar = document.querySelector('nav.navbar');
  if (navbar) {
    navbar.style.display = 'none';
  }
  
  // Инициализируем обработчик изменения заголовка
  initializeEditableTitle();
  
  // Инициализируем функционал для отображения спикеров
  initializeSpeakerInteraction();
  
  // Инициализируем переключатели для мобильной версии
  initializeMobileToggles();
  
  // Инициализируем функционал для редактирования имён спикеров
  initializeSpeakerEditing();
  
  // Инициализируем функционал для редактирования текста сегментов
  initializeSegmentEditing();
  
  // Ensure speakers sidebar is correctly displayed on desktop
  ensureSpeakersSidebarDisplay();
  
  // Инициализируем модальные окна
  initializeModals();
  
  // Инициализируем мониторинг статуса транскрипта
  initializeStatusMonitoring();
});

function initializeEditableTitle() {
  const titleInput = document.getElementById('transcript-title');
  if (!titleInput) return;
  
  // Сохраняем исходное значение
  originalTitle = titleInput.value;
  
  // Обработчик потери фокуса
  titleInput.addEventListener('blur', function() {
    const newValue = titleInput.value.trim();
    
    // Проверяем, изменилось ли значение
    if (newValue !== originalTitle && newValue !== '') {
      updateTranscriptName(newValue);
    } else if (newValue === '') {
      // Если поле пустое, возвращаем исходное значение
      titleInput.value = originalTitle;
    }
  });
  
  // Обработчик нажатия Enter
  titleInput.addEventListener('keydown', function(e) {
    if (e.key === 'Enter') {
      e.preventDefault();
      titleInput.blur();
    }
  });
}

function updateTranscriptName(newName) {
  const titleInput = document.getElementById('transcript-title');
  const transcriptId = titleInput.dataset.transcriptId;
  
  // Отправляем PATCH-запрос на обновление имени
  fetch(`/transcripts/${transcriptId}/update/`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRFToken': getCookie('csrftoken')
    },
    body: JSON.stringify({
      name: newName
    })
  })
  .then(response => {
    if (!response.ok) {
      // Преобразуем ответ в JSON, даже если это ошибка
      return response.json().then(data => {
        throw new Error(data.error || `Ошибка ${response.status}: ${response.statusText}`);
      }).catch(e => {
        // Если ошибка не в формате JSON, используем статус и текст статуса
        if (e instanceof SyntaxError) {
          throw new Error(`Ошибка ${response.status}: ${response.statusText}`);
        }
        throw e;
      });
    }
    return response.json();
  })
  .then(data => {
    if (data.success) {
      // Обновляем исходное значение
      originalTitle = newName;
      // Обновляем заголовок вкладки
      document.title = `${newName} - Wave to Words`;
    } else {
      throw new Error(data.error || 'Произошла ошибка при обновлении');
    }
  })
  .catch(error => {
    console.error('Ошибка:', error);
    // Возвращаем исходное значение в случае ошибки
    titleInput.value = originalTitle;
    alert('Не удалось обновить название: ' + error.message);
  });
}

// Функция для инициализации взаимодействия со спикерами
function initializeSpeakerInteraction() {
  // Проверяем, есть ли на странице элементы спикеров
  const speakerItems = document.querySelectorAll('.speaker-item');
  if (speakerItems.length === 0) return;
  
  // Добавляем обработчики кликов на элементы спикеров
  speakerItems.forEach(item => {
    item.addEventListener('click', function() {
      const speakerId = this.dataset.speakerId;
      const isActive = this.classList.contains('active');
      
      // Если спикер уже активен, то снимаем выделение
      if (isActive) {
        clearSpeakerHighlighting();
        return;
      }
      
      // Убираем класс active у всех спикеров
      speakerItems.forEach(s => s.classList.remove('active'));
      
      // Добавляем класс active текущему спикеру
      this.classList.add('active');
      
      // Получаем имя спикера
      const speakerName = this.querySelector('.speaker-name').textContent;
      
      // Подсвечиваем сегменты выбранного спикера
      highlightSpeakerSegments(speakerName, speakerId);
    });
  });
  
  // Добавляем обработчик для кнопки сброса выделения
  const toggleButton = document.getElementById('toggle-speakers');
  if (toggleButton) {
    toggleButton.addEventListener('click', clearSpeakerHighlighting);
  }
  
  // Добавляем слушатель прокрутки для фиксированных элементов
  window.addEventListener('scroll', handleScroll);
  
  // Инициализируем обработчик для кнопки прокрутки наверх
  initializeScrollToTop();
}

// Функция для очистки выделения спикеров
function clearSpeakerHighlighting() {
  // Снимаем выделение со всех спикеров
  const speakerItems = document.querySelectorAll('.speaker-item');
  speakerItems.forEach(item => {
    item.classList.remove('active');
  });
  
  // Снимаем выделение со всех сегментов
  const segments = document.querySelectorAll('.transcript-segment');
  segments.forEach(segment => {
    segment.classList.remove('segment-highlighted');
  });
  
  // Сбрасываем флаг прокрутки
  window.hasScrolled = false;
}

// Функция для подсветки сегментов выбранного спикера
function highlightSpeakerSegments(speakerName, speakerId) {
  // Находим все сегменты транскрипта
  const segments = document.querySelectorAll('.transcript-segment');
  
  // Сначала снимаем выделение со всех сегментов
  segments.forEach(segment => {
    segment.classList.remove('segment-highlighted');
  });
  
  // Затем подсвечиваем только сегменты выбранного спикера
  let foundSegments = false;
  let firstSegment = null;
  
  segments.forEach(segment => {
    if (segment.dataset.speakerId === speakerId) {
      segment.classList.add('segment-highlighted');
      
      if (!foundSegments) {
        firstSegment = segment;
        foundSegments = true;
      }
    }
  });
  
  // Прокручиваем до первого сегмента этого спикера (только если нашли сегменты)
  if (foundSegments && firstSegment && !window.hasScrolled) {
    firstSegment.scrollIntoView({ behavior: 'smooth', block: 'center' });
    window.hasScrolled = true;
    
    // Сбрасываем флаг прокрутки через небольшую задержку
    setTimeout(() => {
      window.hasScrolled = false;
    }, 100);
  }
}

// Функция для обработки прокрутки и фиксированных элементов
function handleScroll() {
  // Получаем высоту шапки
  const header = document.querySelector('.fixed-header');
  const headerHeight = header ? header.offsetHeight : 0;
  
  // Получаем контент и боковую панель спикеров
  const content = document.querySelector('.transcript-content');
  const sidebar = document.querySelector('.speakers-sidebar');
  
  if (!sidebar || !content) return;
  
  // Если доступна IntersectionObserver API, используем её для фиксации сайдбара
  if ('IntersectionObserver' in window && !window.sidebarObserver) {
    const sidebarObserver = new IntersectionObserver(
      (entries) => {
        entries.forEach(entry => {
          if (!entry.isIntersecting) {
            // Если сайдбар не виден, фиксируем его
            sidebar.style.position = 'fixed';
            sidebar.style.top = '0';
            sidebar.style.right = '0';
            sidebar.style.height = '100vh';
          } else {
            // Иначе возвращаем обычное позиционирование
            sidebar.style.position = 'sticky';
            sidebar.style.top = '0';
            sidebar.style.height = '100%';
          }
        });
      },
      { 
        threshold: 0,
        rootMargin: `-${headerHeight}px 0px 0px 0px`
      }
    );
    
    sidebarObserver.observe(sidebar);
    window.sidebarObserver = sidebarObserver;
  }
}

// Функция для инициализации кнопки прокрутки наверх
function initializeScrollToTop() {
  const scrollToTopBtn = document.getElementById('scrollToTop');
  const transcriptContent = document.querySelector('.transcript-content');
  
  if (!scrollToTopBtn || !transcriptContent) return;
  
  // Показываем кнопку при прокрутке вниз
  transcriptContent.addEventListener('scroll', function() {
    if (transcriptContent.scrollTop > 300) {
      scrollToTopBtn.classList.add('visible');
    } else {
      scrollToTopBtn.classList.remove('visible');
    }
  });
  
  // Прокручиваем наверх при клике
  scrollToTopBtn.addEventListener('click', function() {
    transcriptContent.scrollTo({
      top: 0,
      behavior: 'smooth'
    });
  });
}

function getCookie(name) {
  let cookieValue = null;
  if (document.cookie && document.cookie !== '') {
    const cookies = document.cookie.split(';');
    for (let i = 0; i < cookies.length; i++) {
      const cookie = cookies[i].trim();
      if (cookie.substring(0, name.length + 1) === (name + '=')) {
        cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
        break;
      }
    }
  }
  return cookieValue;
}

// Функция для инициализации переключателей мобильной версии
function initializeMobileToggles() {
  // Metadata toggle
  const metadataToggle = document.getElementById('metadata-toggle');
  const fileMetadata = document.getElementById('file-metadata');
  
  if (metadataToggle && fileMetadata) {
    // Set initial state - arrow pointing down
    const metadataIcon = metadataToggle.querySelector('i');
    if (metadataIcon) {
      metadataIcon.className = 'bi bi-chevron-down';
    }
    
    // Collapse/expand metadata
    metadataToggle.addEventListener('click', function() {
      const isCollapsed = fileMetadata.classList.contains('collapsed');
      
      // Toggle classes
      fileMetadata.classList.toggle('collapsed');
      metadataToggle.classList.toggle('active');
      
      // Set the correct arrow direction based on state
      const icon = metadataToggle.querySelector('i');
      if (icon) {
        if (isCollapsed) {
          // If it was collapsed and we're expanding - arrow up
          icon.className = 'bi bi-chevron-up';
        } else {
          // If it was expanded and we're collapsing - arrow down
          icon.className = 'bi bi-chevron-down';
        }
      }
    });
    
    // By default collapse on mobile devices
    if (window.innerWidth <= 768) {
      fileMetadata.classList.add('collapsed');
      // Don't add active class to keep arrow pointing down
      const icon = metadataToggle.querySelector('i');
      if (icon) {
        // By default arrow down for collapsed state
        icon.className = 'bi bi-chevron-down';
      }
    }
  }
  
  // Speakers toggle
  const speakersToggle = document.getElementById('speakers-mobile-toggle');
  
  // Check if the speakers toggle exists
  if (!speakersToggle) return;
  
  const speakersList = document.querySelector('.speakers-sidebar');
  if (!speakersList) return;
  
  const speakersIcon = speakersToggle.querySelector('i');
  const speakerItems = document.querySelectorAll('.speaker-item');
  
  // Only apply these styles on mobile
  if (window.innerWidth <= 768) {
    // Reset any previously set classes or styles
    speakersList.classList.remove('expanded');
    speakersList.style.maxHeight = '0';
    speakersList.style.opacity = '0';
  } else {
    // For desktop, ensure the sidebar is visible
    speakersList.style.maxHeight = '';
    speakersList.style.opacity = '';
  }
  
  // Set initial icon state - arrow pointing down
  if (speakersIcon) {
    speakersIcon.className = 'bi bi-chevron-down';
  }
  
  // Event listener for window resize
  window.addEventListener('resize', function() {
    if (window.innerWidth > 768) {
      // Reset styles for desktop
      speakersList.style.maxHeight = '';
      speakersList.style.opacity = '';
    } else {
      // Reset for mobile if not expanded
      if (!speakersList.classList.contains('expanded')) {
        speakersList.style.maxHeight = '0';
        speakersList.style.opacity = '0';
      }
    }
  });
  
  // Toggle for speakers list
  speakersToggle.addEventListener('click', function() {
    if (speakersList.classList.contains('expanded')) {
      // Close the panel
      speakersList.classList.remove('expanded');
      speakersList.style.maxHeight = '0';
      speakersList.style.opacity = '0';
      if (speakersIcon) {
        speakersIcon.className = 'bi bi-chevron-down';
      }
      speakersToggle.classList.remove('active');
    } else {
      // Open the panel
      speakersList.classList.add('expanded');
      speakersList.style.maxHeight = '250px';
      speakersList.style.opacity = '1';
      if (speakersIcon) {
        speakersIcon.className = 'bi bi-chevron-up';
      }
      speakersToggle.classList.add('active');
      
      // Scroll to the toggle position to ensure it's visible
      const togglePosition = speakersToggle.getBoundingClientRect().top + window.pageYOffset;
      window.scrollTo({
        top: togglePosition - 10,
        behavior: 'smooth'
      });
    }
  });
  
  // Close speaker panel when a speaker is selected on mobile
  speakerItems.forEach(item => {
    item.addEventListener('click', function() {
      if (window.innerWidth <= 768) {
        // Small delay to allow for the highlight effect
        setTimeout(() => {
          speakersList.classList.remove('expanded');
          speakersList.style.maxHeight = '0';
          speakersList.style.opacity = '0';
          if (speakersIcon) {
            speakersIcon.className = 'bi bi-chevron-down';
          }
          speakersToggle.classList.remove('active');
        }, 300);
      }
    });
  });
}

// Функция для инициализации редактирования имён спикеров
function initializeSpeakerEditing() {
  const speakerItems = document.querySelectorAll('.speaker-item');
  
  speakerItems.forEach(item => {
    const speakerId = item.dataset.speakerId;
    const nameSpan = item.querySelector('.speaker-name');
    const nameInput = item.querySelector('.speaker-name-input');
    const editBtn = item.querySelector('.edit-speaker-btn');
    const saveBtn = item.querySelector('.save-speaker-btn');
    const speakerAvatar = item.querySelector('.speaker-avatar');
    
    if (!nameSpan || !nameInput || !editBtn || !saveBtn || !speakerAvatar) return;
    
    // Оригинальное имя спикера
    let originalName = nameSpan.textContent;
    
    // Обработчик нажатия на кнопку редактирования
    editBtn.addEventListener('click', function(e) {
      e.stopPropagation(); // Предотвращаем выделение спикера
      enterEditMode();
    });
    
    // Обработчик нажатия на кнопку сохранения
    saveBtn.addEventListener('click', function(e) {
      e.stopPropagation(); // Предотвращаем выделение спикера
      saveSpeakerName();
    });
    
    // Обработчик нажатия клавиши Enter в поле ввода
    nameInput.addEventListener('keydown', function(e) {
      if (e.key === 'Enter') {
        e.preventDefault();
        saveSpeakerName();
      } else if (e.key === 'Escape') {
        exitEditMode(true); // Отменяем изменения
      }
    });
    
    // Обработчик потери фокуса полем ввода
    nameInput.addEventListener('blur', function() {
      saveSpeakerName();
    });
    
    // Функция для входа в режим редактирования
    function enterEditMode() {
      // Сохраняем текущее имя
      originalName = nameSpan.textContent;
      
      // Показываем поле ввода и кнопку сохранения
      nameSpan.style.display = 'none';
      nameInput.style.display = 'block';
      
      // Принудительно скрываем кнопку редактирования с высоким приоритетом
      editBtn.style.setProperty('display', 'none', 'important');
      
      // Показываем кнопку сохранения
      saveBtn.style.display = 'flex';
      
      // Устанавливаем значение поля ввода и фокус
      nameInput.value = originalName;
      nameInput.focus();
      nameInput.select();
      
      // Обновляем иконку для кнопки сохранения
      const saveIcon = saveBtn.querySelector('i');
      if (saveIcon) {
        saveIcon.className = 'bi bi-check';
      }
    }
    
    // Функция для выхода из режима редактирования
    function exitEditMode(revert = false) {
      // Если нужно отменить изменения
      if (revert) {
        nameInput.value = originalName;
      }
      
      // Скрываем поле ввода и кнопку сохранения
      nameSpan.style.display = 'inline';
      nameInput.style.display = 'none';
      
      // Принудительно скрываем кнопку сохранения
      saveBtn.style.setProperty('display', 'none', 'important');
      
      // Показываем кнопку редактирования в зависимости от устройства
      if (window.innerWidth <= 768) {
        // Для мобильных - принудительно показываем
        editBtn.style.setProperty('display', 'flex', 'important');
      } else {
        // Для десктопа - стандартное поведение через CSS
        editBtn.style.removeProperty('display');
      }
      
      // Обновляем иконку для кнопки редактирования
      const editIcon = editBtn.querySelector('i');
      if (editIcon) {
        editIcon.className = 'bi bi-pencil';
      }
    }
    
    // Функция для сохранения имени спикера
    function saveSpeakerName() {
      const newName = nameInput.value.trim();
      
      // Проверяем, изменилось ли имя и не пустое ли оно
      if (newName !== originalName && newName !== '') {
        // Отправляем запрос на обновление имени спикера
        updateSpeakerName(speakerId, newName);
      } else if (newName === '') {
        // Если поле пустое, возвращаем исходное значение
        nameInput.value = originalName;
      }
      
      exitEditMode();
    }
    
    // Функция для обновления имени спикера на сервере
    function updateSpeakerName(speakerId, newName) {
      // Получаем CSRF-токен
      const csrftoken = getCookie('csrftoken');
      
      // Отправляем PATCH-запрос на обновление имени
      fetch(`/transcripts/speakers/${speakerId}/update/`, {
        method: 'PATCH',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrftoken
        },
        body: JSON.stringify({
          name: newName
        })
      })
      .then(response => {
        if (!response.ok) {
          return response.json().then(data => {
            throw new Error(data.error || `Ошибка ${response.status}: ${response.statusText}`);
          });
        }
        return response.json();
      })
      .then(data => {
        if (data.success) {
          // Обновляем имя в списке спикеров
          nameSpan.textContent = newName;
          
          // Обновляем аватар (первую букву)
          speakerAvatar.textContent = newName.charAt(0);
          
          // Обновляем имя во всех сегментах этого спикера
          updateSegmentsSpeakerName(speakerId, newName);
          
          // Запоминаем новое исходное имя
          originalName = newName;
        } else {
          throw new Error(data.error || 'Произошла ошибка при обновлении');
        }
      })
      .catch(error => {
        console.error('Ошибка:', error);
        // Возвращаем исходное имя в случае ошибки
        nameSpan.textContent = originalName;
        alert('Не удалось обновить имя спикера: ' + error.message);
      });
    }
    
    // Функция для обновления имени спикера во всех сегментах
    function updateSegmentsSpeakerName(speakerId, newName) {
      const segments = document.querySelectorAll(`.transcript-segment[data-speaker-id="${speakerId}"]`);
      
      segments.forEach(segment => {
        const speakerNameElement = segment.querySelector('.segment-speaker-name');
        if (speakerNameElement) {
          speakerNameElement.textContent = newName;
        }
      });
    }
  });
}

// Функция для инициализации редактирования текста сегментов
function initializeSegmentEditing() {
  const segments = document.querySelectorAll('.transcript-segment');
  
  segments.forEach(segment => {
    const segmentId = segment.dataset.segmentId;
    const textContent = segment.querySelector('.segment-text-content');
    const textInput = segment.querySelector('.segment-text-input');
    const editBtn = segment.querySelector('.edit-segment-btn');
    const saveBtn = segment.querySelector('.save-segment-btn');
    
    if (!textContent || !textInput || !editBtn || !saveBtn) return;
    
    // Оригинальный текст сегмента
    let originalText = textContent.textContent;
    
    // Обработчик нажатия на кнопку редактирования
    editBtn.addEventListener('click', function(e) {
      e.stopPropagation(); // Предотвращаем другие действия
      enterEditMode();
    });
    
    // Обработчик нажатия на кнопку сохранения
    saveBtn.addEventListener('click', function(e) {
      e.stopPropagation(); // Предотвращаем другие действия
      saveSegmentText();
    });
    
    // Обработчик нажатия клавиш в поле ввода
    textInput.addEventListener('keydown', function(e) {
      // Для Escape отменяем изменения
      if (e.key === 'Escape') {
        exitEditMode(true); // Отменяем изменения
      }
      
      // Для Ctrl+Enter или Command+Enter сохраняем изменения
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
        e.preventDefault();
        saveSegmentText();
      }
    });
    
    // Обработчик ввода для автоматического изменения высоты
    textInput.addEventListener('input', function() {
      autoResizeTextarea(this);
    });
    
    // Функция для входа в режим редактирования
    function enterEditMode() {
      // Сохраняем текущий текст
      originalText = textContent.textContent;
      
      // Показываем поле ввода и кнопку сохранения
      textContent.style.display = 'none';
      textInput.style.display = 'block';
      
      // Принудительно скрываем кнопку редактирования с высоким приоритетом
      editBtn.style.setProperty('display', 'none', 'important');
      
      // Показываем кнопку сохранения
      saveBtn.style.display = 'flex';
      
      // Устанавливаем значение поля ввода и фокус
      textInput.value = originalText;
      
      // Обновляем иконку для кнопки сохранения
      const saveIcon = saveBtn.querySelector('i');
      if (saveIcon) {
        saveIcon.className = 'bi bi-check';
      }
      
      // Автоматически регулируем высоту текстового поля
      autoResizeTextarea(textInput);
      
      textInput.focus();
      
      // Ставим курсор в конец текста
      textInput.setSelectionRange(textInput.value.length, textInput.value.length);
    }
    
    // Функция для выхода из режима редактирования
    function exitEditMode(revert = false) {
      // Если нужно отменить изменения
      if (revert) {
        textInput.value = originalText;
      }
      
      // Скрываем поле ввода и кнопку сохранения
      textContent.style.display = '';
      textInput.style.display = 'none';
      
      // Принудительно скрываем кнопку сохранения
      saveBtn.style.setProperty('display', 'none', 'important');
      
      // Показываем кнопку редактирования в зависимости от устройства
      if (window.innerWidth <= 768) {
        // Для мобильных - принудительно показываем
        editBtn.style.setProperty('display', 'flex', 'important');
      } else {
        // Для десктопа - стандартное поведение через CSS
        editBtn.style.removeProperty('display');
      }
      
      // Обновляем иконку для кнопки редактирования
      const editIcon = editBtn.querySelector('i');
      if (editIcon) {
        editIcon.className = 'bi bi-pencil';
      }
    }
    
    // Функция для сохранения текста сегмента
    function saveSegmentText() {
      const newText = textInput.value.trim();
      
      // Проверяем, изменился ли текст и не пустой ли он
      if (newText !== originalText && newText !== '') {
        // Отправляем запрос на обновление текста сегмента
        updateSegmentText(segmentId, newText);
      } else if (newText === '') {
        // Если поле пустое, возвращаем исходное значение
        textInput.value = originalText;
      }
      
      exitEditMode();
    }
    
    // Функция для обновления текста сегмента на сервере
    function updateSegmentText(segmentId, newText) {
      // Получаем CSRF-токен
      const csrftoken = getCookie('csrftoken');
      
      // Отправляем PATCH-запрос на обновление текста
      fetch(`/transcripts/segments/${segmentId}/update/`, {
        method: 'PATCH',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrftoken
        },
        body: JSON.stringify({
          text: newText
        })
      })
      .then(response => {
        if (!response.ok) {
          return response.json().then(data => {
            throw new Error(data.error || `Ошибка ${response.status}: ${response.statusText}`);
          });
        }
        return response.json();
      })
      .then(data => {
        if (data.success) {
          // Обновляем текст на странице
          textContent.textContent = newText;
          
          // Запоминаем новый исходный текст
          originalText = newText;
        } else {
          throw new Error(data.error || 'Произошла ошибка при обновлении');
        }
      })
      .catch(error => {
        console.error('Ошибка:', error);
        // Возвращаем исходный текст в случае ошибки
        textContent.textContent = originalText;
        alert('Не удалось обновить текст сегмента: ' + error.message);
      });
    }
  });
}

// Функция для автоматического изменения высоты текстового поля
function autoResizeTextarea(textarea) {
  // Сбрасываем высоту, чтобы получить правильное значение scrollHeight
  textarea.style.height = 'auto';
  
  // Устанавливаем высоту равной scrollHeight + небольшой запас
  textarea.style.height = (textarea.scrollHeight) + 'px';
}

// Function to ensure speakers are displayed correctly on desktop
function ensureSpeakersSidebarDisplay() {
  const speakersSidebar = document.querySelector('.speakers-sidebar');
  if (!speakersSidebar) return;
  
  // For desktop view, make sure the sidebar is visible
  if (window.innerWidth > 768) {
    speakersSidebar.style.maxHeight = '';
    speakersSidebar.style.opacity = '1';
    speakersSidebar.style.display = 'flex';
  }
}

function updateStatusUI(newStatus, oldStatus) {
  console.log(`Обновление UI для статуса: ${newStatus} (было: ${oldStatus})`);
  
  const statusIndicator = document.querySelector('.status-indicator');
  const mainContent = document.querySelector('.main-content');
  const container = document.querySelector('.transcript-page-container');
  
  if (!statusIndicator || !container) return;
  
  // Если текущее содержимое уже соответствует запрашиваемому статусу, не обновляем UI заново
  const hasProcessingAnimation = mainContent && mainContent.querySelector('.processing-animation');
  const hasQueuedAnimation = mainContent && mainContent.querySelector('.queued-animation');
  
  if (newStatus === 'processing' && hasProcessingAnimation) {
    console.log('UI уже показывает анимацию обработки, пропускаем обновление');
    return;
  }
  
  if (newStatus === 'queued' && hasQueuedAnimation) {
    console.log('UI уже показывает анимацию очереди, пропускаем обновление');
    return;
  }
  
  // Обновляем класс индикатора статуса
  statusIndicator.classList.remove('status-waiting', 'status-queued', 'status-processing', 'status-completed', 'status-error');
  
  // Обновляем текст статуса
  let statusText = '';
  let statusIcon = '';
  
  switch (newStatus) {
    case 'waiting_for_transcription':
      statusIndicator.classList.add('status-waiting');
      statusText = 'Не запущено';
      statusIcon = '<i class="bi bi-pause-circle"></i>';
      break;
    case 'queued':
      statusIndicator.classList.add('status-queued');
      statusText = 'В очереди';
      statusIcon = '<i class="bi bi-hourglass-split"></i>';
      break;
    case 'processing':
      statusIndicator.classList.add('status-processing');
      statusText = 'Обработка';
      statusIcon = '<i class="bi bi-gear-fill"></i>';
      break;
    case 'completed':
      statusIndicator.classList.add('status-completed');
      statusText = 'Завершено';
      statusIcon = '<i class="bi bi-check-circle"></i>';
      break;
    case 'error':
      statusIndicator.classList.add('status-error');
      statusText = 'Ошибка';
      statusIcon = '<i class="bi bi-exclamation-triangle"></i>';
      break;
    default:
      statusText = newStatus;
      statusIcon = '<i class="bi bi-info-circle"></i>';
  }
  
  statusIndicator.innerHTML = `${statusIcon} ${statusText}`;
  
  // Если статус изменился на 'processing' или 'queued', показываем соответствующую анимацию
  if ((newStatus === 'processing' || newStatus === 'queued') && mainContent) {
    // Удаляем текущее содержимое
    mainContent.innerHTML = '';
    
    // Создаем и добавляем соответствующую анимацию
    const animationContainer = document.createElement('div');
    animationContainer.className = `status-animation-container ${newStatus === 'processing' ? 'processing-animation' : 'queued-animation'}`;
    
    const animationIcon = document.createElement('div');
    animationIcon.className = 'animation-icon';
    animationIcon.innerHTML = newStatus === 'processing' ? 
      '<i class="bi bi-gear-wide-connected"></i>' : 
      '<i class="bi bi-hourglass-split"></i>';
    
    const animationText = document.createElement('div');
    animationText.className = 'animation-text';
    animationText.textContent = newStatus === 'processing' ? 
      'Обработка аудио...' : 
      'В очереди на обработку';
    
    const animationSubtext = document.createElement('div');
    animationSubtext.className = 'animation-subtext';
    animationSubtext.textContent = newStatus === 'processing' ? 
      'Наши цифровые уши внимательно слушают аудио и превращают его в текст. Это может занять некоторое время.' : 
      'Ваш файл в очереди на обработку. Как только появится возможность, мы начнем преобразование в текст.';
    
    animationContainer.appendChild(animationIcon);
    animationContainer.appendChild(animationText);
    animationContainer.appendChild(animationSubtext);
    
    mainContent.appendChild(animationContainer);
  }
  
  // Если статус изменился на 'completed', перезагружаем страницу для отображения результатов
  if (newStatus === 'completed') {
    // Закрываем соединение перед перезагрузкой
    if (statusEventSource) {
      statusEventSource.close();
      statusEventSource = null;
    }
    
    // Задержка перед перезагрузкой для показа пользователю изменения статуса
    setTimeout(() => {
      window.location.reload();
    }, 1000);
  }
  
  // Если статус изменился на 'error', показываем сообщение об ошибке
  if (newStatus === 'error') {
    // Закрываем соединение
    if (statusEventSource) {
      statusEventSource.close();
      statusEventSource = null;
    }
    
    if (mainContent) {
      // Удаляем текущее содержимое
      mainContent.innerHTML = '';
      
      // Создаем и добавляем сообщение об ошибке
      const errorContainer = document.createElement('div');
      errorContainer.className = 'status-animation-container';
      errorContainer.style.color = 'var(--error-color)';
      
      const errorIcon = document.createElement('div');
      errorIcon.className = 'animation-icon';
      errorIcon.innerHTML = '<i class="bi bi-exclamation-triangle"></i>';
      
      const errorText = document.createElement('div');
      errorText.className = 'animation-text';
      errorText.textContent = 'Произошла ошибка';
      
      const errorSubtext = document.createElement('div');
      errorSubtext.className = 'animation-subtext';
      errorSubtext.textContent = 'При обработке транскрипта возникла ошибка. Пожалуйста, попробуйте еще раз или обратитесь в службу поддержки.';
      
      const reloadButton = document.createElement('button');
      reloadButton.className = 'btn-common btn-highlight';
      reloadButton.style.marginTop = '1.5rem';
      reloadButton.innerHTML = '<i class="bi bi-arrow-clockwise"></i> Перезагрузить страницу';
      reloadButton.addEventListener('click', () => window.location.reload());
      
      errorContainer.appendChild(errorIcon);
      errorContainer.appendChild(errorText);
      errorContainer.appendChild(errorSubtext);
      errorContainer.appendChild(reloadButton);
      
      mainContent.appendChild(errorContainer);
    }
  }
}

// Функция для инициализации модальных окон
function initializeModals() {
  // Инициализация модального окна для экспорта
  initializeExportModal();
  
  // Инициализация модального окна для запуска транскрипции
  initializeTranscriptionModal();
}

function initializeExportModal() {
  const exportModal = document.getElementById('export-modal');
  const exportBtn = document.getElementById('export-btn');
  const closeBtn = document.getElementById('close-modal');
  const exportTabs = document.querySelectorAll('.export-tab');
  const exportTabContents = document.querySelectorAll('.export-tab-content');
  const modalContent = exportModal ? exportModal.querySelector('.export-modal-content') : null;
  
  let isMobile = window.innerWidth <= 480;
  
  // Обновляем состояние isMobile при изменении размера окна
  window.addEventListener('resize', function() {
    isMobile = window.innerWidth <= 480;
  });
  
  // Показываем модальное окно при нажатии на кнопку экспорта
  if (exportBtn && exportModal) {
    exportBtn.addEventListener('click', function() {
      exportModal.style.display = 'flex';
      document.body.style.overflow = 'hidden';
      
      // Анимация на мобильных устройствах
      if (isMobile && modalContent) {
        modalContent.style.transform = 'translateY(0)';
      }
    });
  }
  
  // Закрываем модальное окно при нажатии на кнопку закрытия
  if (closeBtn) {
    closeBtn.addEventListener('click', closeModal);
  }
  
  // Закрываем модальное окно при клике вне его содержимого
  if (exportModal) {
    exportModal.addEventListener('click', function(event) {
      if (event.target === exportModal) {
        closeModal();
      }
    });
  }
  
  // Переключение между вкладками
  if (exportTabs.length && exportTabContents.length) {
    exportTabs.forEach(tab => {
      tab.addEventListener('click', function() {
        const tabName = this.getAttribute('data-tab');
        
        // Убираем активный класс у всех вкладок и контента
        exportTabs.forEach(t => t.classList.remove('active'));
        exportTabContents.forEach(c => c.classList.remove('active'));
        
        // Добавляем активный класс нужной вкладке и контенту
        this.classList.add('active');
        document.getElementById(`${tabName}-tab`).classList.add('active');
      });
    });
  }
  
  // Функция для закрытия модального окна
  function closeModal() {
    if (isMobile && modalContent) {
      // На мобильных устройствах сначала анимируем закрытие
      modalContent.style.transform = 'translateY(100%)';
      
      // Затем скрываем модальное окно
      setTimeout(function() {
        exportModal.style.display = 'none';
        document.body.style.overflow = '';
        // Сбрасываем трансформацию после закрытия
        modalContent.style.transform = '';
      }, 300);
    } else {
      // На десктопах сразу скрываем
      exportModal.style.display = 'none';
      document.body.style.overflow = '';
    }
  }
}

function initializeTranscriptionModal() {
  const transcriptionModal = document.getElementById('transcription-modal');
  const startTranscriptionBtn = document.getElementById('start-transcription-btn');
  const closeTranscriptionModal = document.getElementById('close-transcription-modal');
  const confirmTranscriptionBtn = document.getElementById('confirm-transcription-btn');
  const cancelTranscriptionBtn = document.getElementById('cancel-transcription-btn');
  const closeErrorBtn = document.getElementById('close-error-btn');
  const modalContent = transcriptionModal ? transcriptionModal.querySelector('.export-modal-content') : null;
  
  let isMobile = window.innerWidth <= 480;
  
  // Обновляем состояние isMobile при изменении размера окна
  window.addEventListener('resize', function() {
    isMobile = window.innerWidth <= 480;
  });
  
  if (!transcriptionModal || !startTranscriptionBtn) return;
  
  // Показываем модальное окно при нажатии на кнопку "Превратить в текст"
  startTranscriptionBtn.addEventListener('click', function() {
    // Если пользователь не авторизован, перенаправляем на страницу входа
    const isAuthenticated = document.querySelector('.transcript-page-container').dataset.isAuthenticated === "true";
    if (!isAuthenticated) {
      const loginUrl = startTranscriptionBtn.dataset.loginUrl;
      window.location.href = loginUrl;
      return;
    }
    
    // Получаем ID транскрипта
    const transcriptId = document.getElementById('transcript-title').dataset.transcriptId;
    
    // Проверяем баланс минут перед запуском
    fetch(`/transcripts/${transcriptId}/check-minutes/`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': getCookie('csrftoken')
      }
    })
    .then(response => response.json())
    .then(data => {
      // Показываем модальное окно
      transcriptionModal.style.display = 'flex';
      document.body.style.overflow = 'hidden';
      
      // Анимация на мобильных устройствах
      if (isMobile && modalContent) {
        modalContent.style.transform = 'translateY(0)';
      }
      
      if (data.success) {
        // Показываем содержимое для подтверждения
        document.getElementById('transcription-confirmation-content').style.display = 'block';
        document.getElementById('insufficient-minutes-content').style.display = 'none';
        document.getElementById('processing-content').style.display = 'none';
        document.getElementById('error-content').style.display = 'none';
        
        // Обновляем значения минут
        document.getElementById('required-minutes').textContent = data.required_minutes;
        document.getElementById('minutes-left').textContent = data.minutes_left;
      } else {
        // Показываем сообщение о недостаточном количестве минут
        document.getElementById('transcription-confirmation-content').style.display = 'none';
        document.getElementById('insufficient-minutes-content').style.display = 'block';
        document.getElementById('processing-content').style.display = 'none';
        document.getElementById('error-content').style.display = 'none';
        
        // Обновляем значение требуемых минут
        document.getElementById('required-minutes-insufficient').textContent = data.required_minutes;
      }
    })
    .catch(error => {
      console.error('Ошибка при проверке баланса минут:', error);
      
      // Показываем модальное окно с сообщением об ошибке
      transcriptionModal.style.display = 'flex';
      document.body.style.overflow = 'hidden';
      
      if (isMobile && modalContent) {
        modalContent.style.transform = 'translateY(0)';
      }
      
      // Показываем сообщение об ошибке
      document.getElementById('transcription-confirmation-content').style.display = 'none';
      document.getElementById('insufficient-minutes-content').style.display = 'none';
      document.getElementById('processing-content').style.display = 'none';
      document.getElementById('error-content').style.display = 'block';
      document.getElementById('error-message').textContent = `Ошибка при проверке баланса минут: ${error.message}`;
    });
  });
  
  // Закрываем модальное окно
  function closeModal() {
    if (isMobile && modalContent) {
      // На мобильных устройствах сначала анимируем закрытие
      modalContent.style.transform = 'translateY(100%)';
      
      // Затем скрываем модальное окно
      setTimeout(function() {
        transcriptionModal.style.display = 'none';
        document.body.style.overflow = '';
        // Сбрасываем трансформацию после закрытия
        modalContent.style.transform = '';
      }, 300);
    } else {
      // На десктопах сразу скрываем
      transcriptionModal.style.display = 'none';
      document.body.style.overflow = '';
    }
  }
  
  if (closeTranscriptionModal) {
    closeTranscriptionModal.addEventListener('click', closeModal);
  }
  
  if (cancelTranscriptionBtn) {
    cancelTranscriptionBtn.addEventListener('click', closeModal);
  }
  
  if (closeErrorBtn) {
    closeErrorBtn.addEventListener('click', closeModal);
  }
  
  // Обработчик запуска транскрипции
  if (confirmTranscriptionBtn) {
    confirmTranscriptionBtn.addEventListener('click', function() {
      // Получаем ID транскрипта
      const transcriptId = document.getElementById('transcript-title').dataset.transcriptId;
      
      // Показываем индикатор загрузки в модальном окне
      document.getElementById('transcription-confirmation-content').style.display = 'none';
      document.getElementById('insufficient-minutes-content').style.display = 'none';
      document.getElementById('processing-content').style.display = 'block';
      document.getElementById('error-content').style.display = 'none';
      
      // Сразу обновляем статус на "В очереди" и показываем анимацию
      // Это позволит пользователю видеть изменения мгновенно
      currentTranscriptStatus = 'queued';
      updateStatusUI('queued');
      
      // Скрываем кнопку "Превратить в текст", так как она больше не нужна
      const startTranscriptionBtn = document.getElementById('start-transcription-btn');
      if (startTranscriptionBtn) {
        startTranscriptionBtn.style.display = 'none';
      }
      
      // Запускаем транскрипцию
      fetch(`/transcripts/${transcriptId}/deduct-minutes/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCookie('csrftoken')
        }
      })
      .then(response => {
        if (!response.ok) {
          return response.json().then(data => {
            throw new Error(data.error || `Ошибка ${response.status}`);
          });
        }
        return response.json();
      })
      .then(data => {
        if (data.success) {
          // Закрываем модальное окно
          closeModal();
          
          // Подключаемся к SSE для получения обновлений о статусе
          connectToStatusUpdates(transcriptId);
        } else {
          throw new Error(data.error || 'Неизвестная ошибка');
        }
      })
      .catch(error => {
        console.error('Ошибка при запуске транскрипции:', error);
        
        // В случае ошибки возвращаем статус и отображение кнопки
        currentTranscriptStatus = 'waiting_for_transcription';
        updateStatusUI('waiting_for_transcription');
        
        if (startTranscriptionBtn) {
          startTranscriptionBtn.style.display = 'inline-flex';
        }
        
        // Показываем сообщение об ошибке
        document.getElementById('transcription-confirmation-content').style.display = 'none';
        document.getElementById('insufficient-minutes-content').style.display = 'none';
        document.getElementById('processing-content').style.display = 'none';
        document.getElementById('error-content').style.display = 'block';
        document.getElementById('error-message').textContent = error.message;
      });
    });
  }
}

// Функция для инициализации мониторинга статуса
function initializeStatusMonitoring() {
  const container = document.querySelector('.transcript-page-container');
  if (!container) return;
  
  // Получаем текущий статус и ID транскрипта
  const transcriptId = document.getElementById('transcript-title')?.dataset.transcriptId;
  if (!transcriptId) return;
  
  // Определяем текущий статус из класса индикатора статуса
  const statusIndicator = document.querySelector('.status-indicator');
  if (statusIndicator) {
    if (statusIndicator.classList.contains('status-queued')) {
      currentTranscriptStatus = 'queued';
      // Обновляем UI для показа анимации
      updateStatusUI('queued');
    } else if (statusIndicator.classList.contains('status-processing')) {
      currentTranscriptStatus = 'processing';
      // Обновляем UI для показа анимации
      updateStatusUI('processing');
    } else if (statusIndicator.classList.contains('status-completed')) {
      currentTranscriptStatus = 'completed';
    } else if (statusIndicator.classList.contains('status-error')) {
      currentTranscriptStatus = 'error';
    } else if (statusIndicator.classList.contains('status-waiting')) {
      currentTranscriptStatus = 'waiting_for_transcription';
    }
  }
  
  // Скрываем кнопку "Превратить в текст", если статус не waiting_for_transcription
  const startTranscriptionBtn = document.getElementById('start-transcription-btn');
  if (startTranscriptionBtn && currentTranscriptStatus !== 'waiting_for_transcription') {
    startTranscriptionBtn.style.display = 'none';
  }
  
  // Если транскрипт в состоянии queued или processing, подключаемся к SSE
  if (['queued', 'processing'].includes(currentTranscriptStatus)) {
    console.log(`Инициализация отслеживания статуса для транскрипта ${transcriptId} (текущий статус: ${currentTranscriptStatus})`);
    connectToStatusUpdates(transcriptId);
  }
}

// Функция для подключения к SSE и получения обновлений о статусе
function connectToStatusUpdates(transcriptId) {
  // Закрываем предыдущее соединение, если оно существует
  if (statusEventSource) {
    statusEventSource.close();
    statusEventSource = null;
  }
  
  console.log(`Подключение к SSE для транскрипта ${transcriptId}...`);
  
  // Создаем новое SSE подключение
  try {
    statusEventSource = new EventSource(`/transcripts/${transcriptId}/status-updates/`);
    
    // Обработчик подключения
    statusEventSource.onopen = function() {
      console.log('SSE соединение успешно установлено');
    };
    
    // Обработчик получения сообщений
    statusEventSource.onmessage = function(event) {
      try {
        const data = JSON.parse(event.data);
        console.log(`Получено обновление статуса:`, data);
        
        // Проверяем, изменился ли статус
        if (data.status && data.status !== currentTranscriptStatus) {
          console.log(`Статус изменился: ${currentTranscriptStatus} -> ${data.status}`);
          
          // Обновляем текущий статус
          const oldStatus = currentTranscriptStatus;
          currentTranscriptStatus = data.status;
          
          // Обновляем UI в соответствии с новым статусом
          updateStatusUI(data.status, oldStatus);
        }
      } catch (error) {
        console.error(`Ошибка при обработке данных статуса:`, error);
      }
    };
    
    // Обработчик ошибок
    statusEventSource.onerror = function(error) {
      console.error(`Ошибка SSE соединения для статуса:`, error);
      
      // Закрываем текущее соединение в случае ошибки
      if (statusEventSource) {
        statusEventSource.close();
        statusEventSource = null;
      }
      
      // Пробуем переподключиться через 5 секунд в случае ошибки,
      // но только если статус все еще требует мониторинга
      if (['queued', 'processing'].includes(currentTranscriptStatus)) {
        console.log(`Попытка переподключения к статусу транскрипта через 5 секунд...`);
        setTimeout(() => {
          connectToStatusUpdates(transcriptId);
        }, 5000);
      }
    };
    
    return statusEventSource;
  } catch (error) {
    console.error(`Ошибка при создании SSE подключения:`, error);
    return null;
  }
} 