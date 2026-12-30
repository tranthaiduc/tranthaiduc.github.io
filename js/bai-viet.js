/* Mở và đóng pop-up clip và banner. Bạn không cần sửa file này.
   Clip của mỗi bài lấy từ data-video="..." trong index.html (dán link YouTube). */
(function () {
  function videoId(value) {
    var v = (value || '').trim();
    var m = v.match(/(?:youtu\.be\/|[?&]v=|\/embed\/|\/shorts\/|\/live\/)([\w-]{11})/);
    if (m) return m[1];
    return /^[\w-]{11}$/.test(v) ? v : '';
  }

  document.querySelectorAll('.post').forEach(function (post) {
    var id = videoId(post.dataset.video);
    var card = post.querySelector('.card');
    var dialog = post.querySelector('dialog');

    // Social Clip có một clip ở đầu bài; News có thể nhúng clip giữa bài bằng <div class="clip" data-video="...">
    var clips = Array.prototype.map.call(dialog.querySelectorAll('.clip'), function (box) {
      var link = box.dataset.video || post.dataset.video;
      var clipId = videoId(link);
      if (!clipId) box.hidden = true; // Bài chưa có clip thì chỉ hiện chữ
      if (clipId && /\/shorts\//.test(link)) box.classList.add('doc'); // Link Shorts là clip dọc
      return { box: box, id: clipId, title: box.dataset.title || 'Clip: ' + dialog.querySelector('h2').textContent };
    });

    // Ảnh bìa lấy tự động từ clip, trừ khi bạn đã tự chèn ảnh
    if (id && !card.querySelector('img')) {
      var img = new Image();
      img.loading = 'lazy';
      img.width = 480;
      img.height = 360;
      img.src = 'https://i.ytimg.com/vi/' + id + '/hqdefault.jpg';
      img.alt = '';
      card.querySelector('.frame').replaceChildren(img);
    }

    card.addEventListener('click', function () {
      clips.forEach(function (clip) {
        if (!clip.id) return;
        if (location.protocol === 'file:') {
          clip.box.textContent = 'YouTube clips only play once the site is online.';
          return;
        }
        var frame = document.createElement('iframe');
        frame.src = 'https://www.youtube-nocookie.com/embed/' + clip.id + '?rel=0';
        frame.title = clip.title;
        frame.allow = 'autoplay; encrypted-media; picture-in-picture; fullscreen';
        frame.allowFullscreen = true;
        frame.referrerPolicy = 'strict-origin-when-cross-origin';
        clip.box.replaceChildren(frame);
      });
      dialog.showModal();
      dialog.scrollTop = 0;
    });

    dialog.querySelector('.close').addEventListener('click', function () { dialog.close(); });
    // Bấm ra vùng tối bên ngoài thì đóng
    dialog.addEventListener('click', function (e) { if (e.target === dialog) dialog.close(); });
    // Đóng pop-up thì dừng clip
    dialog.addEventListener('close', function () {
      clips.forEach(function (clip) { clip.box.replaceChildren(); });
      dialog.querySelectorAll('video').forEach(function (video) { video.pause(); });
    });
  });

  // See more: News và Social Clip hiện 6 bài đầu, Social Banner hiện 6 banner đầu mỗi mùa
  function seeMore(list, items, limit, name) {
    var rest = Array.prototype.slice.call(items, limit);
    if (!rest.length) return;
    var more = document.createElement('button');
    var setHidden = function (hide) {
      rest.forEach(function (item) { item.hidden = hide; });
      more.textContent = hide ? 'See more' : 'See less';
      more.setAttribute('aria-label', more.textContent + ', ' + name);
      more.setAttribute('aria-expanded', String(!hide));
    };
    more.type = 'button';
    more.className = 'see-more';
    more.addEventListener('click', function () {
      var hide = !rest[0].hidden;
      setHidden(hide);
      if (hide) more.scrollIntoView({ block: 'center' });
    });
    list.after(more);
    setHidden(true);
  }
  document.querySelectorAll('.posts').forEach(function (list) {
    seeMore(list, list.querySelectorAll('.post'), 6, list.previousElementSibling.textContent);
  });
  document.querySelectorAll('.season').forEach(function (season) {
    seeMore(season.querySelector('.posters'), season.querySelectorAll('.posters a'), 6, season.querySelector('h5').textContent);
  });

  // Bấm vào banner hoặc ảnh sự kiện thì mở ảnh lớn, xem tiếp bằng nút hoặc phím mũi tên.
  // Mỗi nhóm lướt riêng: toàn bộ Social Banner là một nhóm, mỗi sự kiện là một nhóm.
  var groups = document.querySelectorAll('.banners, .event-body');
  if (groups.length) {
    var banners = [];
    var zoom = document.createElement('dialog');
    zoom.className = 'zoom';
    zoom.innerHTML = '<button class="close" type="button" aria-label="Close">×</button><img alt="">' +
      '<div class="zoom-bar"><button class="step prev" type="button" aria-label="Previous image"></button>' +
      '<p aria-live="polite"></p><button class="step next" type="button" aria-label="Next image"></button></div>';
    document.body.append(zoom);
    var big = zoom.querySelector('img');
    var place = zoom.querySelector('p');
    var current = 0;
    var show = function (index) {
      current = (index + banners.length) % banners.length;
      var link = banners[current];
      big.src = link.href;
      big.alt = link.querySelector('img').alt;
      zoom.setAttribute('aria-label', big.alt);
      place.textContent = (current + 1) + ' / ' + banners.length;
    };
    groups.forEach(function (group) {
      var links = Array.prototype.slice.call(group.querySelectorAll('.posters a, .gallery a'));
      links.forEach(function (link, index) {
        link.addEventListener('click', function (e) {
          if (e.ctrlKey || e.metaKey || e.shiftKey) return;
          e.preventDefault();
          banners = links;
          show(index);
          zoom.showModal();
        });
      });
    });
    zoom.querySelector('.prev').addEventListener('click', function () { show(current - 1); });
    zoom.querySelector('.next').addEventListener('click', function () { show(current + 1); });
    zoom.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowLeft') show(current - 1);
      if (e.key === 'ArrowRight') show(current + 1);
    });
    zoom.querySelector('.close').addEventListener('click', function () { zoom.close(); });
    zoom.addEventListener('click', function (e) { if (e.target === zoom) zoom.close(); });
    // Đóng xong thì trỏ về ảnh đang xem
    zoom.addEventListener('close', function () {
      if (banners[current].hidden) banners[current].closest('.season').querySelector('.see-more').click();
      banners[current].focus();
    });
  }

  // Thanh chuyển mục: đếm số bài và đánh dấu mục đang xem
  var tabs = Array.prototype.map.call(document.querySelectorAll('.tabs a'), function (link) {
    var title = document.querySelector(link.getAttribute('href'));
    var block = title.nextElementSibling;
    link.querySelector('.count').textContent = block.querySelectorAll('.post, .posters a').length;
    return { link: link, title: title };
  });
  if (tabs.length) {
    var waiting = false;
    var mark = function () {
      waiting = false;
      var active = tabs[0];
      tabs.forEach(function (tab) {
        if (tab.title.getBoundingClientRect().top < window.innerHeight * 0.4) active = tab;
      });
      tabs.forEach(function (tab) {
        if (tab === active) tab.link.setAttribute('aria-current', 'true');
        else tab.link.removeAttribute('aria-current');
      });
    };
    window.addEventListener('scroll', function () {
      if (!waiting) { waiting = true; requestAnimationFrame(mark); }
    }, { passive: true });
    mark();
  }
})();
