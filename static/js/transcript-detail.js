// Переменная для хранения исходного значения заголовка
let originalTitle = '';

document.addEventListener('DOMContentLoaded', function() {
  // Скрываем навбар
  const navbar = document.querySelector('nav.navbar');
  if (navbar) {
    navbar.style.display = 'none';
  }
  
  // Инициализируем обработчик изменения заголовка
  initializeEditableTitle();
  
  // Инициализируем обработчик для кнопки старта транскрипции
  initializeTranscriptionButton();
  
  // Инициализируем функционал для отображения спикеров
  initializeSpeakerInteraction();
  
  // Инициализируем переключатели для мобильной версии
  initializeMobileToggles();
  
  // Инициализируем функционал для редактирования имён спикеров
  initializeSpeakerEditing();
  
  // Инициализируем функционал для редактирования текста сегментов
  initializeSegmentEditing();
});

function initializeTranscriptionButton() {
  const startBtn = document.getElementById('start-transcription-btn');
  if (!startBtn) return;
  
  startBtn.addEventListener('click', function() {
    // Меняем вид кнопки
    startBtn.disabled = true;
    startBtn.innerHTML = '<i class="bi bi-hourglass-split"></i> Запуск транскрипции...';
    
    // Получаем ID транскрипта
    const titleInput = document.getElementById('transcript-title');
    const transcriptId = titleInput.dataset.transcriptId;
    
    // Отправляем запрос на изменение статуса
    updateTranscriptStatus('queued', transcriptId)
      .then(data => {
        if (data.success) {
          // Обновляем UI: меняем статус и скрываем только кнопку "Превратить в текст", а не весь контейнер
          updateStatusUI('queued');
          startBtn.style.display = 'none';
        } else {
          throw new Error(data.error || 'Не удалось запустить транскрипцию');
        }
      })
      .catch(error => {
        console.error('Ошибка:', error);
        // Возвращаем кнопку в исходное состояние
        startBtn.disabled = false;
        startBtn.innerHTML = '<i class="bi bi-file-earmark-text"></i> Превратить в текст';
        alert('Не удалось запустить транскрипцию: ' + error.message);
      });
  });
}

function updateStatusUI(newStatus) {
  const statusBar = document.querySelector('.status-indicator');
  if (!statusBar) return;
  
  // Удаляем все классы статусов
  statusBar.classList.remove(
    'status-waiting', 
    'status-queued', 
    'status-processing', 
    'status-completed', 
    'status-error'
  );
  
  // Добавляем класс нового статуса
  if (newStatus === 'waiting_for_transcription') {
    statusBar.classList.add('status-waiting');
  } else {
    statusBar.classList.add(`status-${newStatus}`);
  }
  
  // Обновляем текст статуса
  let statusText = '';
  let statusIcon = '';
  
  switch(newStatus) {
    case 'waiting_for_transcription':
      statusText = 'Не запущено';
      statusIcon = '<i class="bi bi-pause-circle"></i>';
      break;
    case 'queued':
      statusText = 'В очереди';
      statusIcon = '<i class="bi bi-hourglass-split"></i>';
      break;
    case 'processing':
      statusText = 'Обработка';
      statusIcon = '<i class="bi bi-gear-fill"></i>';
      break;
    case 'completed':
      statusText = 'Завершено';
      statusIcon = '<i class="bi bi-check-circle"></i>';
      break;
    case 'error':
      statusText = 'Ошибка';
      statusIcon = '<i class="bi bi-exclamation-triangle"></i>';
      break;
    default:
      statusText = newStatus;
      statusIcon = '<i class="bi bi-info-circle"></i>';
  }
  
  statusBar.innerHTML = `${statusIcon} ${statusText}`;
}

function updateTranscriptStatus(newStatus, transcriptId) {
  // Получаем CSRF-токен из куки
  const csrftoken = getCookie('csrftoken');
  
  // Отправляем PATCH-запрос на обновление статуса
  return fetch(`/transcripts/${transcriptId}/update/`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRFToken': csrftoken
    },
    body: JSON.stringify({
      status: newStatus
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
  });
}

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
  // Переключатель метаданных
  const metadataToggle = document.getElementById('metadata-toggle');
  const fileMetadata = document.getElementById('file-metadata');
  
  if (metadataToggle && fileMetadata) {
    // Устанавливаем исходное состояние - стрелка вниз
    const icon = metadataToggle.querySelector('i');
    if (icon) {
      icon.className = 'bi bi-chevron-down';
    }
    
    // Свертывание/развертывание метаданных
    metadataToggle.addEventListener('click', function() {
      const isCollapsed = fileMetadata.classList.contains('collapsed');
      
      // Переключаем классы
      fileMetadata.classList.toggle('collapsed');
      metadataToggle.classList.toggle('active');
      
      // Устанавливаем правильное направление стрелки в зависимости от состояния
      const icon = metadataToggle.querySelector('i');
      if (icon) {
        if (isCollapsed) {
          // Если было свернуто и мы разворачиваем - стрелка вверх
          icon.className = 'bi bi-chevron-up';
        } else {
          // Если было развернуто и мы сворачиваем - стрелка вниз
          icon.className = 'bi bi-chevron-down';
        }
      }
    });
    
    // По умолчанию свертываем на мобильных устройствах
    if (window.innerWidth <= 768) {
      fileMetadata.classList.add('collapsed');
      // Не добавляем active класс, чтобы сохранить стрелку вниз
      const icon = metadataToggle.querySelector('i');
      if (icon) {
        // По умолчанию стрелка вниз для свернутого состояния
        icon.className = 'bi bi-chevron-down';
      }
    }
  }
  
  // Переключатель списка спикеров
  const speakersMobileToggle = document.getElementById('speakers-mobile-toggle');
  const speakersSidebar = document.querySelector('.speakers-sidebar');
  
  if (speakersMobileToggle && speakersSidebar) {
    // Устанавливаем исходное состояние - стрелка вниз
    const icon = speakersMobileToggle.querySelector('i');
    if (icon) {
      icon.className = 'bi bi-chevron-down';
    }
    
    // Свертывание/развертывание списка спикеров
    speakersMobileToggle.addEventListener('click', function() {
      const isExpanded = speakersSidebar.classList.contains('expanded');
      
      // Переключаем классы
      speakersSidebar.classList.toggle('expanded');
      speakersMobileToggle.classList.toggle('active');
      
      // Устанавливаем правильное направление стрелки в зависимости от состояния
      const icon = speakersMobileToggle.querySelector('i');
      if (icon) {
        if (isExpanded) {
          // Если было развернуто и мы сворачиваем - стрелка вниз
          icon.className = 'bi bi-chevron-down';
        } else {
          // Если было свернуто и мы разворачиваем - стрелка вверх
          icon.className = 'bi bi-chevron-up';
        }
      }
    });
  }
  
  // Закрываем панель спикеров при выборе спикера на мобильных устройствах
  const speakerItems = document.querySelectorAll('.speaker-item');
  speakerItems.forEach(item => {
    item.addEventListener('click', function() {
      if (window.innerWidth <= 768 && speakersSidebar) {
        // Даем небольшую задержку, чтобы успело сработать выделение спикера
        setTimeout(() => {
          speakersSidebar.classList.remove('expanded');
          if (speakersMobileToggle) {
            speakersMobileToggle.classList.remove('active');
            const icon = speakersMobileToggle.querySelector('i');
            if (icon) {
              // Устанавливаем стрелку вниз для свернутого состояния
              icon.className = 'bi bi-chevron-down';
            }
          }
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