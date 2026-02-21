import streamlit as st
from audio_recorder_streamlit import audio_recorder
from sarvamai import SarvamAI
import os
import tempfile
import wave
import io
import json
import base64



if "accumulated_transcript" not in st.session_state:
    st.session_state.accumulated_transcript = ""

API_KEY = os.getenv("SARVAM_API_KEY")
client = SarvamAI(api_subscription_key=API_KEY)
SECURE_PIN = st.secrets["APP_PIN"]
st.title("🎙️ Sarvam AI Voice & Reasoning App")
user_pin = st.text_input("Enter the PIN to access this app:", type="password")
if user_pin != SECURE_PIN:
    st.warning("🔒 Please enter the correct PIN to unlock the app.")
    st.stop()
st.markdown("Record your voice in an Indian language, process it, and let the AI reason over the input!")

st.sidebar.header("Configuration")

languages = {
    "Auto-detect": "unknown",
    "Hindi": "hi-IN",
    "Bengali": "bn-IN",
    "Gujarati": "gu-IN",
    "Kannada": "kn-IN",
    "Malayalam": "ml-IN",
    "Marathi": "mr-IN",
    "Odia": "od-IN",
    "Punjabi": "pa-IN",
    "Tamil": "ta-IN",
    "Telugu": "te-IN"
}
lang_choice = st.sidebar.selectbox("Select Spoken Language", list(languages.keys()))
lang_code = languages[lang_choice]

modes = {
    "Transcribe (Original Language)": "transcribe",
    "Translate (To English)": "translate",
    "Verbatim (Word-for-Word)": "verbatim",
    "Code-mix (Hinglish/etc.)": "codemix",
    "Romanize (Transliterate)": "translit"
}

mode_choice = st.sidebar.selectbox("Select Audio Processing Mode", list(modes.keys()))
stt_mode = modes[mode_choice]


st.write("### 1. Record your input")

if st.button("🗑️ Start Afresh / Clear Memory"):
    st.session_state.accumulated_transcript = ""
    st.success("Memory cleared! Ready for a new topic.")

audio_bytes = audio_recorder(
    text="Click the mic to start, click again to stop...", 
    recording_color="#ff4b4b", 
    neutral_color="#4b4b4b",
    pause_threshold=20.0 
)
def enforce_audio_limit(audio_data, max_seconds=240):
    try:
        with wave.open(io.BytesIO(audio_data), 'rb') as wav_in:
            params = wav_in.getparams()
            frame_rate = wav_in.getframerate()
            max_frames = int(max_seconds * frame_rate)
            if wav_in.getnframes() <= max_frames:
                return audio_data 
            frames = wav_in.readframes(max_frames)
        out_io = io.BytesIO()
        with wave.open(out_io, 'wb') as wav_out:
            wav_out.setparams(params)
            wav_out.writeframes(frames)
        return out_io.getvalue()
    except Exception:
        return audio_data 

def chunk_audio(audio_data, chunk_length_seconds=29):
    chunks = []
    try:
        with wave.open(io.BytesIO(audio_data), 'rb') as wav_in:
            params = wav_in.getparams()
            frame_rate = wav_in.getframerate()
            n_frames = wav_in.getnframes()
            
            frames_per_chunk = int(chunk_length_seconds * frame_rate)
            
            for i in range(0, n_frames, frames_per_chunk):
                wav_in.setpos(i)
                frames = wav_in.readframes(frames_per_chunk)
                
                out_io = io.BytesIO()
                with wave.open(out_io, 'wb') as wav_out:
                    wav_out.setparams(params)
                    wav_out.writeframes(frames)
                chunks.append(out_io.getvalue())
    except Exception as e:
        st.error(f"Error chunking audio: {e}")
        return [audio_data]
    return chunks

if audio_bytes:
    audio_bytes = enforce_audio_limit(audio_bytes, max_seconds=240)
    st.audio(audio_bytes, format="audio/wav")
    with st.spinner("Analyzing audio and querying Sarvam AI..."):
        audio_chunks = chunk_audio(audio_bytes, chunk_length_seconds=29)
        full_transcript = ""
        
        try:
            for i, chunk in enumerate(audio_chunks):
                with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as tmp_file:
                    tmp_file.write(chunk)
                    tmp_path = tmp_file.name
                
                with open(tmp_path, "rb") as audio_file:
                    stt_response = client.speech_to_text.transcribe(
                        file=audio_file,
                        model="saaras:v3",
                        mode=stt_mode,
                        language_code=lang_code
                    )
                chunk_text = getattr(stt_response, 'transcript', None)
                if not chunk_text and isinstance(stt_response, dict):
                    chunk_text = stt_response.get("transcript", "")

                detected_lang = getattr(stt_response, 'language_code', None)
                if not detected_lang and isinstance(stt_response, dict):
                    detected_lang = stt_response.get("language_code", lang_code)


                if detected_lang and detected_lang != "unknown":
                    st.session_state.spoken_lang_code = detected_lang
                elif "spoken_lang_code" not in st.session_state:
                    st.session_state.spoken_lang_code = "hi-IN"

                full_transcript += f"{chunk_text} "
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            full_transcript = full_transcript.strip()
            
            if not full_transcript:
                st.warning("Could not extract any speech from the audio.")
            else:
                if st.session_state.accumulated_transcript:
                    st.session_state.accumulated_transcript += " " + full_transcript
                else:
                    st.session_state.accumulated_transcript = full_transcript
                st.success("Transcription Appended!")
                with st.expander("Show Current Accumulated Text", expanded=False):
                    st.write(st.session_state.accumulated_transcript)

                memory = st.session_state.accumulated_transcript[-10000:]
                st.write("### 2. Output")
                
                chat_response = client.chat.completions(
                    messages=[
                        {
                            "role": "system", 
                            "content": """You are an intelligent reasoning agent. Analyze the user's input and provide your response in a strict JSON format with exactly two keys:
                            1. "main_reply": The detailed text response, action, or analysis.
                            2. "audio_notes": A short, conversational summary or instruction for the user to hear at the end. Keep this brief and spoken-friendly.
                            Do not output any markdown formatting, only the raw JSON object."""
                        },
                        {
                            "role": "user", 
                            "content": memory 
                        }
                    ],
                    max_tokens=1024
                )
                raw_output = chat_response.choices[0].message.content
                try:
                    clean_json = raw_output.replace("```json", "").replace("```", "").strip()
                    response_data = json.loads(clean_json)
                    main_reply = response_data.get("main_reply", "Could not generate main reply.")
                    audio_notes = response_data.get("audio_notes", "")
                except json.JSONDecodeError:
                    main_reply = raw_output
                    audio_notes = ""
                if audio_notes:
                    st.write("---")
                    st.write("### 🎧 Audio Instructions")
                    st.info(f"*(Transcript: {audio_notes})*")
                    if st.sidebar.checkbox("Generate Audio Reply (Uses API Credits)",   value=True, key="tts_toggle"): 
                        with st.spinner("Generating audio notes..."):
                            try:
                                target_lang = st.session_state.get("spoken_lang_code", "hi-IN")
                                tts_response = client.text_to_speech.convert(
                                    text=audio_notes,
                                    target_language_code=target_lang,
                                    speaker="shubh",
                                    pace=1.1,
                                    speech_sample_rate=22050,
                                    enable_preprocessing=True,
                                    model="bulbul:v3"       
                                )
                                if hasattr(tts_response, 'audios') and tts_response.audios:
                                    audio_base64 = tts_response.audios[0]
                                    audio_bytes_tts = base64.b64decode(audio_base64)
                                    st.audio(audio_bytes_tts, format="audio/wav")
                                else:
                                    st.warning("Audio generation returned an empty response.")
                                    
                            except Exception as e:
                                st.error(f"TTS API Error: {e}")
                    else:
                        st.caption("🔇 Audio generation disabled to save API credits.")
                st.markdown(f"> {main_reply}")
        except Exception as e:
            st.error(f"API Error during processing: {e}")