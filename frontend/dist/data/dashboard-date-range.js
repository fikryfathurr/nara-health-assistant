(function (global) {
  function toDateKey(date) {
    return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
  }

  function subtractCalendarMonths(date, months) {
    const result = new Date(date);
    const dayOfMonth = result.getDate();
    result.setDate(1);
    result.setMonth(result.getMonth() - months);
    const lastDayOfTargetMonth = new Date(
      result.getFullYear(),
      result.getMonth() + 1,
      0
    ).getDate();
    result.setDate(Math.min(dayOfMonth, lastDayOfTargetMonth));
    return result;
  }

  function getBounds(range, todayKey, monthKey) {
    const today = new Date(`${todayKey}T00:00:00`);
    if (range === 'month') {
      const [year, month] = monthKey.split('-').map(Number);
      const start = new Date(year, month - 1, 1);
      const end = new Date(year, month, 0);
      if (end > today) end.setTime(today.getTime());
      return { start: toDateKey(start), end: toDateKey(end) };
    }

    let start = new Date(today);
    if (range === 'last7') {
      start.setDate(start.getDate() - 7);
    } else {
      const months = { last30: 1, last90: 3 }[range];
      if (months) start = subtractCalendarMonths(today, months);
    }
    return { start: toDateKey(start), end: todayKey };
  }

  global.NaraDashboardDateRange = Object.freeze({ getBounds });
})(globalThis);
