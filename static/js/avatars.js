// 9 кастомных новогодних аватарок в стиле «Музлото»
(function () {
  const AVATAR_LIST = [
    { id: 'mandarin', label: 'Мандаринка в шапке' },
    { id: 'cat', label: 'Кот в мишуре' },
    { id: 'deer', label: 'Олень в гирлянде' },
    { id: 'olivier', label: 'Тарелка оливье' },
    { id: 'tree', label: 'Нарядная ёлка' },
    { id: 'bullfinch', label: 'Снегирь в шарфе' },
    { id: 'bear', label: 'Белый медведь' },
    { id: 'popper', label: 'Хлопушка-конфетти' },
    { id: 'mitten', label: 'Шерстяная варежка' }
  ];

  function renderAvatarHtml(av) {
    return `<img class="avatar-img" src="${av.src}" alt="${av.label}" loading="lazy" decoding="async" draggable="false">`;
  }

  window.MeloAvatars = AVATAR_LIST.map((item) => {
    const src = `/static/img/avatars/${item.id}.jpg`;
    const avatar = {
      id: item.id,
      label: item.label,
      src
    };
    const html = renderAvatarHtml(avatar);
    avatar.html = html;
    avatar.svg = html;
    return avatar;
  });

  window.getAvatarHtml = window.getAvatarSvg = function (avatarId) {
    const found = window.MeloAvatars.find((a) => a.id === avatarId);
    return (found || window.MeloAvatars[0]).html;
  };
})();
