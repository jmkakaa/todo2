// Тоггл привычки
async function toggleHandler(e) {
  const checkbox = e.target;
  try {
    const res = await fetch(`/api/habit/toggle/${checkbox.dataset.id}`, { method: 'POST' });
    if (!res.ok) {
      throw new Error('Failed to toggle habit');
    }
    const data = await res.json();
    if (!data.ok) {
      throw new Error(data.error || 'Ошибка при обновлении привычки');
    }
    checkbox.checked = Boolean(data.done);
  } catch (error) {
    console.error(error);
    checkbox.checked = !checkbox.checked;
    alert('Не удалось обновить привычку. Попробуйте ещё раз.');
  }
}

document.querySelectorAll('[data-id]')?.forEach((cb) => {
  cb.addEventListener('change', toggleHandler);
});

// Открытие модалки для добавления привычки
document.getElementById('add-habit-btn')?.addEventListener('click', () => {
  document.getElementById('add-habit-modal').style.display = 'flex';
});

// Добавление привычки
document.getElementById('add-habit-form')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  const formData = new FormData(e.target);
  const data = Object.fromEntries(formData);
  const res = await fetch('/api/habit/add', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(data)
  });
  if (res.ok) {
    location.reload();
    return;
  }
  const body = await res.json().catch(() => ({}));
  alert(body.error || 'Не удалось добавить привычку');
});

// Добавить вес
document.getElementById('add-weight')?.addEventListener('click', async () => {
  const val = parseFloat(document.getElementById('new-weight').value);
  if (isNaN(val)) return;
  const res = await fetch('/api/weight/add', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({value: val})
  });
  if (res.ok) {
    location.reload();
    return;
  }
  const body = await res.json().catch(() => ({}));
  alert(body.error || 'Не удалось сохранить вес');
});

// Рендер графика веса
let weightChart;
function renderWeightChart() {
  const ctx = document.getElementById('weight-chart');
  if (!ctx) return;
  if (typeof Chart === 'undefined') {
    console.warn('Chart.js не загружен');
    return;
  }
  const weights = JSON.parse(ctx.dataset.weights || '[]');
  const labels = weights.map(w => w.date);
  const data = weights.map(w => w.value);
  if (weightChart) weightChart.destroy();
  weightChart = new Chart(ctx, {
    type: 'line',
    data: {
      labels: labels,
      datasets: [{
        label: 'Вес (кг)',
        data: data,
        borderColor: '#667eea',
        tension: 0.1
      }]
    },
    options: {
      responsive: true,
      scales: {
        y: { beginAtZero: false }
      }
    }
  });
}

// Рендер календаря
async function renderCalendar() {
  const cal = document.getElementById('calendar');
  if (!cal) return;
  cal.innerHTML = '';
  const res = await fetch('/api/calendar');
  if (!res.ok) {
    cal.textContent = 'Не удалось загрузить календарь';
    return;
  }
  const data = await res.json();
  const today = new Date();
  const month = today.getMonth();
  const year = today.getFullYear();
  const firstDay = new Date(year, month, 1).getDay() || 7;
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const table = document.createElement('table');
  const thead = document.createElement('thead');
  thead.innerHTML = '<tr><th>Пн</th><th>Вт</th><th>Ср</th><th>Чт</th><th>Пт</th><th>Сб</th><th>Вс</th></tr>';
  table.appendChild(thead);
  const tbody = document.createElement('tbody');
  let row = document.createElement('tr');
  for (let i = 1; i < firstDay; i++) {
    row.appendChild(document.createElement('td'));
  }
  for (let day = 1; day <= daysInMonth; day++) {
    const dateStr = `${year}-${String(month+1).padStart(2,'0')}-${String(day).padStart(2,'0')}`;
    const td = document.createElement('td');
    td.textContent = day;
    const dayData = data[dateStr] || {completed: 0, total: 0};
    const percent = dayData.total ? (dayData.completed / dayData.total) * 100 : 0;
    if (percent === 100) td.classList.add('full-complete');
    else if (percent > 0) td.classList.add('partial-complete');
    else td.classList.add('no-complete');
    row.appendChild(td);
    if ((day + firstDay - 2) % 7 === 6) {
      tbody.appendChild(row);
      row = document.createElement('tr');
    }
  }
  if (row.children.length) tbody.appendChild(row);
  table.appendChild(tbody);
  cal.appendChild(table);
}

// Загрузка на старте
window.addEventListener('load', () => {
  renderWeightChart();
  renderCalendar();
});