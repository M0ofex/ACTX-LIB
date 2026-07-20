import CONFIG from './config.js';

// Now use it anywhere
const API_BASE_URL = CONFIG.API_BASE_URL;
let searchHistory = JSON.parse(localStorage.getItem('actx_history') || '[]');
let worksData = [];
let currentCastList = [];
let castExpanded = false;

function formatList(values) {
    if (!Array.isArray(values) || values.length === 0) {
        return 'N/A';
    }

    return values.filter(Boolean).join(', ');
}

function getAnalyticsTitle(type) {
    if (type === 'movie') {
        return 'Movie Analytics';
    }

    if (type === 'tv') {
        return 'TV Show Analytics';
    }

    return 'Series Analytics';
}

function formatDisplayDate(dateValue) {
    if (!dateValue) {
        return 'TBA';
    }

    const parsedDate = new Date(dateValue);
    if (Number.isNaN(parsedDate.getTime())) {
        return dateValue;
    }

    return new Intl.DateTimeFormat('en-US', {
        month: 'short',
        day: 'numeric',
        year: 'numeric'
    }).format(parsedDate);
}

function renderCast(castList) {
    const castGrid = document.getElementById('castGrid');
    const castToggle = document.getElementById('castToggle');
    castGrid.style.display = 'none';
    castToggle.innerHTML = '<i class="fas fa-user-friends"></i> Show Cast';
    castExpanded = false;
    currentCastList = Array.isArray(castList) ? castList : [];

    if (currentCastList.length > 0) {
        castToggle.style.display = 'inline-block';
    } else {
        castToggle.style.display = 'none';
    }
}

function renderHistory() {
    document.getElementById('history').innerHTML = searchHistory.map(name => `
        <span class="h-tag" onclick="autoSearch('${name}')">${name}</span>
    `).join('');
}

function autoSearch(name) {
    document.getElementById('actorInput').value = name;
    fetchData();
}

async function fetchData() {
    const query = document.getElementById('actorInput').value;
    const errorDisplay = document.getElementById('error-display');
    if (!query) return;

    errorDisplay.style.display = 'none';
    document.getElementById('result').style.display = 'none';
    document.getElementById('loader').style.display = 'block';

    try {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 10000); 

        const res = await fetch(`${API_BASE_URL}/api/search/universal?query=${encodeURIComponent(query)}`, {
            signal: controller.signal
        });
        
        clearTimeout(timeoutId);
        const data = await res.json();
        
        if (data.person && !data.person.error) {
            renderPerson(data.person);
        } else if (data.movie && !data.movie.error) {
            renderMedia(data.movie, 'movie');
        } else if (data.tv && !data.tv.error) {
            renderMedia(data.tv, 'tv');
        } else {
            throw new Error("EMPTY_DATA");
        }

        document.getElementById('loader').style.display = 'none';
        document.getElementById('result').style.display = 'flex';

    } catch(e) { 
        document.getElementById('loader').style.display = 'none';
        errorDisplay.style.display = 'block';
        
        if (e.name === 'AbortError' || e.message.includes('Failed to fetch')) {
            errorDisplay.innerText = "🚨 Error: Server unreachable.";
        } else if (e.message === "EMPTY_DATA") {
            errorDisplay.innerText = "🔍 No records found.";
        } else {
            errorDisplay.innerText = "⚠️ Unexpected error.";
        }
    }
}

function renderPerson(data) {
    updateHistory(data.name);
    document.getElementById('p-img').src = data.image || 'https://via.placeholder.com/220x320/1e293b/94a3b8?text=No+Photo';
    document.getElementById('p-name').innerText = data.name;
    document.getElementById('p-bio').innerHTML = `Born: ${data.birthday}<br>Place: ${data.place}`;
    document.getElementById('section-title').innerText = "FILMOGRAPHY";
    
    document.getElementById('lbl-1').innerHTML = '<i class="fas fa-user-tag"></i> Character:';
    document.getElementById('lbl-3').innerHTML = '<i class="fas fa-video"></i> Director:';
    document.getElementById('lbl-4').innerHTML = '<i class="fas fa-hourglass-half"></i> Duration:';

    worksData = data.works;
    const worksContainer = document.getElementById('p-works');
    
    worksContainer.innerHTML = data.works.map((m, i) => {
        const initial = m.title ? m.title.charAt(0).toUpperCase() : '?';
        const fallbackSrc = `https://via.placeholder.com/105x155/1e293b/00d2ff?text=${initial}`;
        return `
        <div class="movie-item" onclick="showDetail(${i}, this)">
            <img class="movie-poster" 
                 src="${m.poster || fallbackSrc}" 
                 title="${m.title} - ${m.character}"
                 onerror="this.onerror=null; this.src='${fallbackSrc}';">
        </div>
        `;
    }).join('');

    document.getElementById('detailPanel').style.display = 'none';
    document.getElementById('crewToggle').style.display = 'none';
    document.getElementById('crewGrid').style.display = 'none';
    document.getElementById('castToggle').style.display = 'none';
    document.getElementById('castGrid').style.display = 'none';
    setupHorizontalScroll();
}

function renderMedia(data, type) {
    updateHistory(data.title);
    document.getElementById('p-img').src = data.poster || 'https://via.placeholder.com/220x320';
    document.getElementById('p-name').innerText = data.title;
    
    const releaseDateObj = new Date(data.release_date);
    const isReleased = data.status === "Released" || releaseDateObj <= new Date();
    const releaseLabel = isReleased ? "Released:" : "Expected:";
    const formattedReleaseDate = formatDisplayDate(data.release_date);
    
    document.getElementById('p-bio').innerHTML = `<b>${releaseLabel}</b> ${formattedReleaseDate}<br>Genres: ${data.genres.join(', ')}`;
    document.getElementById('section-title').innerText = "OVERVIEW";
    document.getElementById('p-works').innerHTML = `<p class="overview-text">${data.overview.trim()}</p>`;
    
    const panel = document.getElementById('detailPanel');
    panel.style.display = 'block';
    document.getElementById('m-title').innerText = getAnalyticsTitle(type);
    
    document.getElementById('lbl-1').innerHTML = type === 'movie' ? 
        '<i class="fas fa-video"></i> Director:' : 
        '<i class="fas fa-users"></i> Creator:';

    document.getElementById('lbl-3').innerHTML = type === 'movie' ? 
        '<i class="fas fa-clock"></i> Runtime:' : 
        '<i class="fas fa-list-ol"></i> Episodes:';

    document.getElementById('lbl-4').innerHTML = type === 'movie' ? 
        '<i class="fas fa-money-bill-wave"></i> Budget:' : 
        '<i class="fas fa-layer-group"></i> Seasons:';

    document.getElementById('m-char').innerText = data.director || data.creator || 'N/A';
    document.getElementById('m-rel').innerText = data.status;
    document.getElementById('m-dir').innerText = type === 'movie' ? `${data.runtime} min` : data.episodes_count;

    if (type === 'movie') {
        document.getElementById('m-dur').innerText = data.budget > 0 
            ? new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(data.budget)
            : "Not Disclosed";
    } else {
        document.getElementById('m-dur').innerText = data.seasons_count;
    }

    document.getElementById('m-rate').innerText = data.rating;
    document.getElementById('m-writ').innerText = data.writer || "N/A";
    document.getElementById('m-country').innerText = formatList(data.production_countries);
    document.getElementById('m-company').innerText = formatList(data.production_companies);

    renderCast(data.cast);
    renderCrew(data.crew);
}

function toggleCast() {
    const grid = document.getElementById('castGrid');
    const btn = document.getElementById('castToggle');
    if (grid.style.display === 'none' || grid.style.display === '') {
        grid.style.display = 'grid';
        castExpanded = true;
        grid.innerHTML = currentCastList.map(member => `
            <a class="cast-item" href="${API_BASE_URL}/api/person/${member.id}/imdb" target="_blank" rel="noopener noreferrer" title="Open IMDb profile">
                <img class="cast-photo" src="${member.image || 'https://via.placeholder.com/120x170/1e293b/94a3b8?text=No+Photo'}" alt="${member.name}">
                <span class="cast-name">${member.name}</span>
                <span class="cast-role">${member.role || 'N/A'}</span>
                <span class="cast-cta">IMDb profile</span>
            </a>
        `).join('');
        btn.innerHTML = '<i class="fas fa-user-friends"></i> Hide Cast';
    } else {
        grid.style.display = 'none';
        castExpanded = false;
        btn.innerHTML = '<i class="fas fa-user-friends"></i> Show Cast';
    }
}

function toggleCastMore() {
    const grid = document.getElementById('castGrid');
    const btn = document.getElementById('castMoreToggle');

    castExpanded = !castExpanded;
    const renderList = castExpanded ? currentCastList : currentCastList.slice(0, CAST_PREVIEW_COUNT);

    grid.innerHTML = renderList.map(member => `
        <div class="cast-item">
            <img class="cast-photo" src="${member.image || 'https://via.placeholder.com/120x170/1e293b/94a3b8?text=No+Photo'}" alt="${member.name}">
            <span class="cast-name">${member.name}</span>
            <span class="cast-role">${member.role || 'N/A'}</span>
        </div>
    `).join('');

    btn.innerHTML = castExpanded
        ? '<i class="fas fa-chevron-up"></i> Less'
        : '<i class="fas fa-chevron-down"></i> More Cast';
}

function toggleCrew() {
    const grid = document.getElementById('crewGrid');
    const btn = document.getElementById('crewToggle');
    if (grid.style.display === 'none' || grid.style.display === '') {
        grid.style.display = 'grid';
        btn.innerHTML = '<i class="fas fa-times"></i> Hide Crew';
    } else {
        grid.style.display = 'none';
        btn.innerHTML = '<i class="fas fa-users"></i> Show Crew';
    }
}

function renderCrew(crewList) {
    const crewGrid = document.getElementById('crewGrid');
    const crewToggle = document.getElementById('crewToggle');
    crewGrid.style.display = 'none';
    crewToggle.innerHTML = '<i class="fas fa-users"></i> Show Crew';

    if (crewList && crewList.length > 0) {
        crewToggle.style.display = 'inline-block';
        crewGrid.innerHTML = crewList.map(member => `
            <div class="crew-item">
                <span class="crew-name">${member.name}</span>
                <span class="crew-job">${member.job || member.role}</span>
            </div>
        `).join('');
    } else {
        crewToggle.style.display = 'none';
    }
}

function updateHistory(name) {
    if (!searchHistory.includes(name)) {
        searchHistory.unshift(name);
        searchHistory = searchHistory.slice(0, 3);
        localStorage.setItem('actx_history', JSON.stringify(searchHistory));
        renderHistory();
    }
}

async function showDetail(index, element) {
    document.querySelectorAll('.movie-item').forEach(el => el.classList.remove('active'));
    element.classList.add('active');
    const m = worksData[index];
    const panel = document.getElementById('detailPanel');
    const grid = document.getElementById('detailGrid');
    
    panel.style.display = 'block';
    grid.style.opacity = '0.3';
    
    document.getElementById('m-title').innerText = m.title;
    document.getElementById('m-char').innerText = m.character;
    
    const movieDateObj = new Date(m.release);
    const isReleased = m.release && movieDateObj <= new Date();
    document.getElementById('lbl-2').innerHTML = `<i class="fas fa-info-circle"></i> ${isReleased ? "Released:" : "Expected:"}`;
    document.getElementById('m-rel').innerText = formatDisplayDate(m.release);

    try {
        const res = await fetch(`${API_BASE_URL}/api/movie/${m.id}`);
        const extra = await res.json();
        document.getElementById('m-dir').innerText = extra.director || 'N/A';
        document.getElementById('m-dur').innerText = `${extra.runtime || 0} min`;
        document.getElementById('m-rate').innerText = extra.rating || '0';
        document.getElementById('m-writ').innerText = extra.writer || 'N/A';
        document.getElementById('m-country').innerText = formatList(extra.production_countries);
        document.getElementById('m-company').innerText = formatList(extra.production_companies);
        renderCast(extra.cast);
        grid.style.opacity = '1';
        renderCrew(extra.crew);
    } catch(e) { console.error("Metadata retrieval failed"); }
}

function setupHorizontalScroll() {
    const strip = document.querySelector('.movies-strip');
    if (!strip) return;
    strip.addEventListener('wheel', (e) => {
        if (e.deltaY !== 0) {
            e.preventDefault();
            strip.scrollLeft += e.deltaY; 
        }
    }, { passive: false });
}

function setupCastScroll() {
    const castGrid = document.getElementById('castGrid');
    if (!castGrid) return;

    castGrid.addEventListener('wheel', (e) => {
        if (e.deltaY !== 0) {
            e.preventDefault();
            castGrid.scrollLeft += e.deltaY;
        }
    }, { passive: false });
}

document.getElementById('actorInput').addEventListener('keypress', function(e) {
    if (e.key === 'Enter') {
        fetchData();
    }
});

renderHistory();
setupCastScroll();

window.autoSearch = autoSearch;
window.fetchData = fetchData;
window.showDetail = showDetail;
window.toggleCrew = toggleCrew;
window.toggleCast = toggleCast;
