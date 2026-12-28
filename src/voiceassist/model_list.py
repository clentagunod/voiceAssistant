"""Everything that can be downloaded: the models, and the parts that need one.

Exact versions and checksums, so everyone gets the same files that were tested.
"""

from dataclasses import dataclass

_HUB = "https://huggingface.co"
_PIPER = "rhasspy/piper-voices/resolve/6992629d6fdfcf57cbf19cae34e747a532a390f6"
# Made by fans, and not a part of Piper's own collection. See “Licences” in the README.
_JARVIS = "jgkawell/jarvis/resolve/37f8763122312665f091d1fc760abaf1f79b02cc/en/en_GB/jarvis/medium"


@dataclass(frozen=True)
class ModelFile:
    path: str
    url: str
    size: int
    sha256: str
    archive: str = ""  # "zip" or "gztar": unpacked, so that path is a folder


@dataclass(frozen=True)
class Model:
    """Something the Models page can download and delete.

    Those with the same job replace each other, and the setting of that job has the key of the one
    in use; see CHOSEN_BY.
    """

    key: str
    job: str
    name: str
    about: str
    files: tuple[ModelFile, ...]

    @property
    def size(self) -> int:
        return sum(file.size for file in self.files)


SPEECH, VOICE, LANGUAGE, PART = "speech", "voice", "language", "part"
CHOSEN_BY = {SPEECH: "whisper.model", VOICE: "voice.model", LANGUAGE: "language.model"}


def _files(folder: str, source: str, *files: tuple[str, int, str]) -> tuple[ModelFile, ...]:
    return tuple(
        ModelFile(f"{folder}/{name}", f"{_HUB}/{source}/{name}", size, checksum)
        for name, size, checksum in files
    )


def _voice(name: str, about: str, place: str, model: tuple[int, str], notes: tuple[int, str]):
    key = "-".join(place.split("/")[1:])
    files = _files("piper", f"{_PIPER}/{place}", (f"{key}.onnx", *model))
    return Model(
        key,
        VOICE,
        name,
        about,
        files + _files("piper", f"{_PIPER}/{place}", (f"{key}.onnx.json", *notes)),
    )


# The English models of Whisper share their dictionary.
_WORDS = (
    (
        "tokenizer.json",
        2_128_466,
        "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    ),
    ("vocabulary.txt", 422_309, "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf"),
)
# llama.cpp 1.2.0, which runs language models. Vulkan works with graphics cards of any brand.
_LLAMA = ModelFile(
    "language/llama.cpp-1.2.0",
    "https://github.com/ggml-org/llama.cpp/releases/download/b13368"
    "/llama-b13368-bin-ubuntu-vulkan-x64.tar.gz",
    29_003_767,
    "cf3808175fe69d93f2b5283a9585638603cb61a7b4e6bb7e03fc2f8994ebddd5",
    archive="gztar",
)

# What every start needs: it hears its name with the small one, and compares phrases with the other.
_BASIC = _files(
    "whisper-tiny.en",
    "Systran/faster-whisper-tiny.en/resolve/0d3d19a32d3338f10357c0889762bd8d64bbdeba",
    ("config.json", 2_317, "14b1b421a90349bc551b881461426b561a874049cb9e4c4864f2ca384f6a7cc5"),
    *_WORDS,
    ("model.bin", 75_537_502, "1a5afae06a4db91c975c9a9d78be5cc110ee4ea022ad57d55492e4550e936b2a"),
) + (
    ModelFile(
        "minilm/model_quantized.onnx",
        f"{_HUB}/Xenova/all-MiniLM-L6-v2/resolve/751bff37182d3f1213fa05d7196b954e230abad9"
        "/onnx/model_quantized.onnx",
        22_972_370,
        "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1",
    ),
    *_files(
        "minilm",
        "Xenova/all-MiniLM-L6-v2/resolve/751bff37182d3f1213fa05d7196b954e230abad9",
        (
            "tokenizer.json",
            711_661,
            "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0",
        ),
    ),
)

MODELS: tuple[Model, ...] = (
    Model(
        "whisper-base.en",
        SPEECH,
        "Base",
        "The fastest, but it misheard more commands than Small in our test.",
        _files(
            "whisper-base.en",
            "Systran/faster-whisper-base.en/resolve/3d3d5dee26484f91867d81cb899cfcf72b96be6c",
            (
                "config.json",
                2_227,
                "f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb",
            ),
            *_WORDS,
            (
                "model.bin",
                145_216_508,
                "2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef",
            ),
        ),
    ),
    Model(
        "whisper-small.en",
        SPEECH,
        "Small",
        "The best one for commands. With Hardware, a sentence takes about 0.1 seconds.",
        _files(
            "whisper-small.en",
            "Systran/faster-whisper-small.en/resolve/d1d751a5f8271d482d14ca55d9e2deeebbae577f",
            (
                "config.json",
                2_657,
                "666a9605530ac1f61fa8177f3702b4dacec9966749e42610839fcc32661d5fae",
            ),
            *_WORDS,
            (
                "model.bin",
                483_545_366,
                "62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a",
            ),
        ),
    ),
    Model(
        "whisper-large-v3-turbo",
        SPEECH,
        "Large Turbo",
        "The only one that also understands Filipino. It is slower, needs Hardware, and is no "
        "better than Small at commands.",
        _files(
            "whisper-large-v3-turbo",
            "dropbox-dash/faster-whisper-large-v3-turbo"
            "/resolve/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf",
            (
                "config.json",
                2_263,
                "b0253ea6c0d3bea6b1e19e91a02acfd3b53f4467362efcb5a3e6b16c9b3a9b7e",
            ),
            (
                "preprocessor_config.json",
                340,
                "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711",
            ),
            (
                "tokenizer.json",
                2_710_337,
                "297b13372ac43916285644fb9687add3cc62ee2a1adb60da3dc25cc94c1871fd",
            ),
            (
                "vocabulary.json",
                1_068_114,
                "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1",
            ),
            (
                "model.bin",
                1_617_884_929,
                "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da",
            ),
        ),
    ),
    _voice(
        "HFC Female",
        "Woman, American. The one to start with.",
        "en/en_US/hfc_female/medium",
        (63_221_984, "5b3d6e36a33a1eb0e50b54900c229127e3059400885eb5e8f128ff04b31cd73c"),
        (6_385, "8c7ed7408e7a37602ad6aff4785f44ecb69616b0153ec6a23e920713eba51fac"),
    ),
    _voice(
        "Kristin",
        "Woman, American.",
        "en/en_US/kristin/medium",
        (63_531_379, "5849957f929cbf720c258f8458692d6103fff2f0e3d3b19c8259474bb06a18d4"),
        (4_968, "5681426d4aead22195de70531eeeeddb46493cfaffc5764b2ea3db73428b651c"),
    ),
    _voice(
        "LJ Speech",
        "Woman, American, with a clearer sound.",
        "en/en_US/ljspeech/high",
        (114_199_011, "5d4f08ba6a2a48c44592eed3ce56bf85e9de3dd4e20df90541ae68a8310c029a"),
        (4_970, "7e1f4634af596d83cca997fb7a931ba80b70f8a316a2655ee69c55365e0ace14"),
    ),
    _voice(
        "Lessac",
        "Woman, American.",
        "en/en_US/lessac/medium",
        (63_201_294, "5efe09e69902187827af646e1a6e9d269dee769f9877d17b16b1b46eeaaf019f"),
        (4_885, "efe19c417bed055f2d69908248c6ba650fa135bc868b0e6abb3da181dab690a0"),
    ),
    _voice(
        "Amy",
        "Woman, American.",
        "en/en_US/amy/medium",
        (63_221_984, "cf9ccdec59f05adee47173f6fb4d89e8b0c5f30c178748d2572fe4efd1d2724c"),
        (6_289, "27490c2197e3e7b566b051fc0b1dae21200e72b44c209731419effdbbe0789e5"),
    ),
    _voice(
        "Cori",
        "Woman, British, with a clearer sound.",
        "en/en_GB/cori/high",
        (114_219_352, "470b4dd634c98f8a4850d7626ffc3dfc90774628eeef6605a6dd8f88f30a5903"),
        (4_963, "9e7fb5b5671612c22f3c81cbe46c1ae87b031a4632bcb509e499dad6f1e2adec"),
    ),
    _voice(
        "Alba",
        "Woman, Scottish.",
        "en/en_GB/alba/medium",
        (63_221_984, "1f9da809b6da1ef4190bb5dd6cce4f4af803274539e9cf9e0693085150bac3d7"),
        (6_295, "ed4b1f015a8aae5eb26d4bdeed7b712c660f5698a0dd954aa6df9c8be60b900b"),
    ),
    _voice(
        "Jenny (Dioco)",  # Her licence asks for this name.
        "Woman, Irish.",
        "en/en_GB/jenny_dioco/medium",
        (63_221_984, "62ba183a504cfcd8816ec1b50ee856ed318ccc9dd22fd0bedd7d839c95dfa20e"),
        (6_375, "2d28804145e37cf6b277d17417769a2c84f6e4157273678dfe495240cc6e00e9"),
    ),
    _voice(
        "Joe",
        "Man, American.",
        "en/en_US/joe/medium",
        (63_221_984, "abf4b998e34045cbd00eaf050de2de620f81ded6eb8b85a24b022a1c2b3f08d2"),
        (6_284, "9b91a652090ffa8a49e36569afa9acc8ead2b3a22a950e8e6ca11914f3e85d56"),
    ),
    _voice(
        "John",
        "Man, American.",
        "en/en_US/john/medium",
        (63_531_379, "789c6c875726e627ddee93d51d8727859abe9c091c3d141591f4b83c2072e988"),
        (4_965, "af60f177b6b550f3d7a302720c0fb89e7f94a82b5dca464775ef63b1c69ba09a"),
    ),
    _voice(
        "Ryan",
        "Man, American.",
        "en/en_US/ryan/medium",
        (63_221_984, "33b53106e049f68a51f014e4fa10bf5a04e0f7d6668692dc05228cc4554c1d71"),
        (6_382, "d29061675e660113d51f81650e922134d94cab750271f9ce2bcb05121f925a60"),
    ),
    _voice(
        "Northern English Male",
        "Man, British.",
        "en/en_GB/northern_english_male/medium",
        (63_221_984, "41199d55776c142c151e018cf77bea80ca5f01b7b834f81cd781df5b751bf2fb"),
        (6_267, "0159d481609238e47e31114496d004b86d7b49d1f95a81adfb6e5ff758d99013"),
    ),
    _voice(
        "Alan",
        "Man, British.",
        "en/en_GB/alan/medium",
        (63_221_984, "149984ff0aedb53d9d5a0051f5ce5d0532bca5237d7a8f16ec624d4d98904dd1"),
        (6_251, "7031e69a78c5341023de991664157704abc5c2e1e8068cdf0e91c7338fcfe685"),
    ),
    Model(
        "jarvis-medium",
        VOICE,
        "Jarvis",
        "Man, British. Made by fans to sound like the computer in the Iron Man films. Only for "
        "yourself.",
        _files(
            "piper",
            _JARVIS,
            (
                "jarvis-medium.onnx",
                63_511_038,
                "3f6534bd4050931b4c7d16ef777bafa2d90eb1e7baa8af9358623ffe609506da",
            ),
            (
                "jarvis-medium.onnx.json",
                7_266,
                "f2c2d77f64ed6e771fc7d2defa59cd47d6bd03c3e7602c732d63ea46954f2553",
            ),
        ),
    ),
    Model(
        "Qwen3.5-0.8B",
        LANGUAGE,
        "Qwen3.5 0.8B",
        "Takes half the memory, but it understands a little less.",
        (
            _LLAMA,
            *_files(
                "language",
                "unsloth/Qwen3.5-0.8B-GGUF/resolve/6ab461498e2023f6e3c1baea90a8f0fe38ab64d0",
                (
                    "Qwen3.5-0.8B-Q4_K_M.gguf",
                    532_517_120,
                    "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517",
                ),
            ),
        ),
    ),
    Model(
        "Qwen3.5-2B",
        LANGUAGE,
        "Qwen3.5 2B",
        "The one to start with. With Hardware, it takes 0.3 seconds for a sentence and 1.5 GB of "
        "the graphics card. With Software it is 2 seconds, and a minute or two to get ready.",
        (
            _LLAMA,
            *_files(
                "language",
                "unsloth/Qwen3.5-2B-GGUF/resolve/f6d5376be1edb4d416d56da11e5397a961aca8ae",
                (
                    "Qwen3.5-2B-Q4_K_M.gguf",
                    1_280_835_840,
                    "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223",
                ),
            ),
        ),
    ),
    Model(
        "Qwen3.5-4B",
        LANGUAGE,
        "Qwen3.5 4B",
        "Understands a little more, but takes 3.5 GB of the graphics card. A card with 4 GB is too "
        "small for it, and with Software it takes minutes to get ready.",
        (
            _LLAMA,
            *_files(
                "language",
                "unsloth/Qwen3.5-4B-GGUF/resolve/e87f176479d0855a907a41277aca2f8ee7a09523",
                (
                    "Qwen3.5-4B-Q4_K_M.gguf",
                    2_740_937_888,
                    "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4",
                ),
            ),
        ),
    ),
    Model(
        "recognition",
        PART,
        "Voice recognition",
        "Tells the saved voices apart.",
        _files(
            "recognition",
            "Wespeaker/wespeaker-voxceleb-resnet34/resolve/ff1ac5bca8ef11e90662b879aa923979e0bd277b",
            (
                "voxceleb_resnet34.onnx",
                26_534_127,
                "9fea6516d7ad6bf0a76c7689f5a49b65d330fad6dde96c91bb4435ffbfe056a1",
            ),
        ),
    ),
    Model(
        "gpu",
        PART,
        "Library for NVIDIA graphics cards",
        "Lets the graphics card understand speech, which is about 5 times faster.",
        (
            ModelFile(
                "gpu/cublas-12.9.3",
                "https://files.pythonhosted.org/packages/7b/ea"
                "/9b6c36aef90766eebb4763aded157039e797ae9789c9c216e960d1d3cd47"
                "/nvidia_cublas_cu12-12.9.3.13-py3-none-manylinux_2_27_x86_64.whl",
                581_217_458,
                "d7d51055f161b317c7105ddaae90e71eda059026074ffef93cf7cde2886bfe72",
                archive="zip",
            ),
        ),
    ),
)

BASIC = "basic"
# What can be downloaded by its name.
PARTS: dict[str, tuple[ModelFile, ...]] = {
    BASIC: _BASIC,
    **{model.key: model.files for model in MODELS},
}


def as_size(count: int) -> str:
    """Bytes the way people read them: 148 MB, 1.6 GB."""
    return f"{count / 1e9:.1f} GB" if count >= 1e9 else f"{count / 1e6:.0f} MB"


def models_for(job: str) -> list[Model]:
    return [model for model in MODELS if model.job == job]


def find_model(key: str) -> Model | None:
    return next((model for model in MODELS if model.key == key), None)
